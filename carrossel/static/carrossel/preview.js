/*
  Preview do Post
  - JS único (sem duplicações) para salvar/gerar/ordenar/paginas
  - Toda comunicação AJAX espera JSON do backend (ok/error).
*/

// =========================
// Helpers de DOM e Config
// =========================

const previewRoot = document.getElementById("previewRoot");

const previewConfig = {
  carouselId: previewRoot?.dataset?.carouselId || "",
  addPageUrlTpl: previewRoot?.dataset?.addPageUrl || "",
  deletePageUrlTpl: previewRoot?.dataset?.deletePageUrl || "",
  reorderPagesUrlTpl: previewRoot?.dataset?.reorderPagesUrl || "",
};

function replaceCarouselId(urlTpl, carouselId) {
  if (!urlTpl || !carouselId) return "";
  return urlTpl.replace("/0/", `/${carouselId}/`);
}

function replaceCarouselAndPage(urlTpl, carouselId, pageId) {
  if (!urlTpl || !carouselId || !pageId) return "";
  return urlTpl.replace("/0/page/0/", `/${carouselId}/page/${pageId}/`);
}

// =========================
// CSRF / Fetch util
// =========================

function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== '') {
    const cookies = document.cookie.split(';');
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === (name + '=')) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

// POST com FormData (retorna JSON se possível; se não, retorna data=null e text com HTML)
async function postForm(url, formData) {
  const csrftoken = getCookie('csrftoken');
  const resp = await fetch(url, {
    method: 'POST',
    body: formData,
    headers: {
      'X-CSRFToken': csrftoken,
      'X-Requested-With': 'XMLHttpRequest',
    },
    credentials: "same-origin",
  });

  const text = await resp.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { data = null; }
  return { resp, data, text };
}

async function postNoBody(url) {
  const csrftoken = getCookie('csrftoken');
  const resp = await fetch(url, {
    method: 'POST',
    headers: {
      'X-CSRFToken': csrftoken,
      'X-Requested-With': 'XMLHttpRequest',
    },
    credentials: "same-origin",
  });

  const text = await resp.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { data = null; }
  return { resp, data, text };
}

// =========================
// Status Global
// =========================

let statusTimer = null;
let batchSaving = false;
const autosaveTimers = new WeakMap();
const autosaveInFlight = new WeakMap();

function setGlobalStatus(msg, state, opts){
  const box = document.getElementById("saveAllStatus");
  const text = document.getElementById("saveAllStatusText");
  if(!box || !text) return;

  box.classList.remove("ok","err","busy");
  box.style.display = "block";
  text.textContent = msg || "";

  if(state === "ok") box.classList.add("ok");
  if(state === "err") box.classList.add("err");
  if(state === "busy") box.classList.add("busy");

  const sticky = opts && opts.sticky;
  if(statusTimer) clearTimeout(statusTimer);
  if(!sticky && state !== "busy"){
    const delay = state === "err" ? 9000 : 4500;
    statusTimer = setTimeout(() => {
      box.style.display = "none";
    }, delay);
  }
}

function snippet(text, max=240){
  const t = (text || "").replace(/\s+/g, " ").trim();
  if(t.length <= max) return t;
  return t.slice(0, max) + "…";
}

function getPageLabel(form, fallbackIndex) {
  const pageNumber = Number.parseInt(form?.dataset?.pageNumber || "", 10);
  if (Number.isInteger(pageNumber) && pageNumber > 0) {
    return `página ${pageNumber}`;
  }
  const pageIndex = Number.parseInt(form?.dataset?.pageIndex || "", 10);
  if (Number.isInteger(pageIndex)) {
    return `página ${pageIndex + 1}`;
  }
  const idx = Number.isInteger(fallbackIndex) ? fallbackIndex + 1 : 1;
  return `página ${idx}`;
}

function clearAutosaveTimer(form) {
  const timer = autosaveTimers.get(form);
  if (timer) {
    clearTimeout(timer);
    autosaveTimers.delete(form);
  }
}

// =========================
// Título editável (capa)
// =========================

(function initTitleEdit(){
  const input = document.getElementById("capaTitleInput");
  if(!input) return;

  let editing = false;

  function enterEdit(){
    if(editing) return;
    editing = true;
    input.removeAttribute("readonly");
    input.focus();
    input.select();
  }

  function saveAndExit(){
    if(!editing) return;
    const form = input.closest("form");
    if(form) form.requestSubmit();
    input.setAttribute("readonly", "readonly");
    editing = false;
  }

  input.addEventListener("click", (e) => {
    if(!editing){
      e.preventDefault();
      enterEdit();
    }
  });

  input.addEventListener("keydown", (e) => {
    if(e.key === "Enter"){
      e.preventDefault();
      saveAndExit();
    }
  });

  input.addEventListener("blur", () => {
    saveAndExit();
  });

  input.addEventListener("title:saved", () => {
    const val = (input.value || "").trim();
    if(document && val){
      document.title = "Preview de " + val;
    }
  });
})();

// =========================
// Salvar tudo / salvar individual
// =========================

async function saveAll(){
  const btn = document.getElementById("btn-save-all");
  const original = btn ? btn.innerHTML : null;
  if(btn){ btn.disabled = true; btn.innerHTML = "Salvando..."; }

  const forms = Array.from(document.querySelectorAll("form.js-save-form"));
  if(!forms.length){
    setGlobalStatus("Nenhum formulário para salvar.","err");
    if(btn){ btn.disabled = false; btn.innerHTML = original; }
    return;
  }

  setGlobalStatus("Salvando alterações (capa, páginas e legenda)...", "busy", { sticky: true });
  batchSaving = true;

  let okCount = 0;
  let failCount = 0;
  const total = forms.length;

  try {
    for(const form of forms){
      const url = form.dataset.saveUrl || form.action;
      const fd = new FormData(form);

      // garante legenda atual
      const legendaEl = document.getElementById("legendaGlobal");
      if(legendaEl && form.classList.contains("js-legend-form")){
        fd.set("legenda", legendaEl.value || "");
      }

      try {
        const { resp, data, text } = await postForm(url, fd);
        const isOk = resp.ok && data && (data.ok === true || data.success === true);

        if(isOk){
          okCount += 1;
          if(form.dataset && form.dataset.kind === "capa-title"){
            const input = document.getElementById("capaTitleInput");
            if(input) input.dispatchEvent(new Event("title:saved"));
          }
        } else {
          failCount += 1;
          console.error("Falha ao salvar:", url, resp.status, data, text);
        }
      } catch (err) {
        failCount += 1;
        console.error("Erro de rede ao salvar:", url, err);
      }

      setGlobalStatus(`Salvando alterações... (${okCount + failCount}/${total})`, "busy", { sticky: true });
    }

    if(failCount === 0){
      setGlobalStatus(`Salvo com sucesso. (${okCount} formulário(s))`, "ok");
    } else {
      setGlobalStatus(
        `Salvou parcialmente: ${okCount} ok, ${failCount} falharam. Abra o console (F12) para detalhes.`,
        "err"
      );
    }
  } finally {
    batchSaving = false;
    if(btn){ btn.disabled = false; btn.innerHTML = original; }
  }
}

(function interceptIndividualSubmit(){
  const forms = document.querySelectorAll("form.js-save-form");
  forms.forEach(form => {
    form.addEventListener("submit", async function(e){
      clearAutosaveTimer(form);
      const submitter = e.submitter;
      if(submitter && submitter.dataset && submitter.dataset.action === "gen"){
        e.preventDefault();
        await gerarImagemFromForm(submitter);
        return;
      }

      e.preventDefault();
      const url = form.dataset.saveUrl || form.action;
      const fd = new FormData(form);

      const legendaEl = document.getElementById("legendaGlobal");
      if(legendaEl && form.classList.contains("js-legend-form")){
        fd.set("legenda", legendaEl.value || "");
      }

      try {
        setGlobalStatus("Salvando...", "busy", { sticky: true });
        const { resp, data, text } = await postForm(url, fd);

        if(resp.ok && data && (data.ok === true || data.success === true)){
          setGlobalStatus("Salvo.", "ok");
          if(form.dataset && form.dataset.kind === "capa-title"){
            const input = document.getElementById("capaTitleInput");
            if(input) input.dispatchEvent(new Event("title:saved"));
          }
        } else {
          console.error("Falha ao salvar:", url, resp.status, data, text);
          const msg = data?.error || data?.detail || `Falha ao salvar. HTTP ${resp.status}. Trecho: ${snippet(text)}`;
          setGlobalStatus(msg, "err");
        }
      } catch (err) {
        console.error("Erro JS ao salvar:", err);
        setGlobalStatus(`Erro ao salvar: ${err.message || err}`, "err");
      }
    });
  });
})();

// =========================
// Auto-save (debounce)
// =========================

async function runAutosave(form) {
  if (!form || autosaveInFlight.get(form) || batchSaving) return;
  autosaveInFlight.set(form, true);

  const formLabel = getPageLabel(form);
  const kind = form.dataset?.kind || "";
  let busyLabel = `Salvando automaticamente (${formLabel})...`;
  if (kind === "legend") busyLabel = "Salvando automaticamente (legenda)...";

  try {
    const url = form.dataset.saveUrl || form.action;
    const fd = new FormData(form);
    const legendaEl = document.getElementById("legendaGlobal");
    if (legendaEl && form.classList.contains("js-legend-form")) {
      fd.set("legenda", legendaEl.value || "");
    }

    setGlobalStatus(busyLabel, "busy", { sticky: true });
    const { resp, data, text } = await postForm(url, fd);
    const isOk = resp.ok && data && (data.ok === true || data.success === true);

    if (isOk) {
      if (kind === "capa-title") {
        const input = document.getElementById("capaTitleInput");
        if (input) input.dispatchEvent(new Event("title:saved"));
      }
      setGlobalStatus("Salvo automaticamente.", "ok");
      return;
    }

    console.error("Falha no auto-save:", url, resp.status, data, text);
    const msg = data?.error || data?.detail || `Falha no auto-save. HTTP ${resp.status}. Trecho: ${snippet(text)}`;
    setGlobalStatus(msg, "err");
  } catch (err) {
    console.error("Erro JS no auto-save:", err);
    setGlobalStatus(`Erro no auto-save: ${err.message || err}`, "err");
  } finally {
    autosaveInFlight.set(form, false);
  }
}

function scheduleAutosave(form) {
  if (!form) return;
  clearAutosaveTimer(form);
  const timer = setTimeout(() => {
    runAutosave(form);
  }, 900);
  autosaveTimers.set(form, timer);
}

function initAutosave() {
  const forms = document.querySelectorAll("form.js-save-form");
  forms.forEach((form) => {
    if (form.dataset?.kind === "capa-title") {
      return;
    }
    const textFields = form.querySelectorAll("input[type='text'], textarea");
    textFields.forEach((field) => {
      if (field.disabled || field.readOnly) return;
      field.addEventListener("input", () => scheduleAutosave(form));
    });
  });
}

// =========================
// Páginas: adicionar / remover / reordenar
// =========================

async function addPage() {
  const carrosselId = previewConfig.carouselId;
  if (!carrosselId) {
    setGlobalStatus("Não foi possível identificar o post.", "err");
    return;
  }

  const url = replaceCarouselId(previewConfig.addPageUrlTpl, carrosselId);
  if(!url){
    setGlobalStatus("URL inválida para adicionar página.", "err");
    return;
  }

  const btn = document.getElementById('btn-add-page');
  const original = btn ? btn.innerHTML : null;
  if (btn) { btn.disabled = true; btn.innerHTML = 'Adicionando...'; }

  const { resp, data, text } = await postNoBody(url);

  if (btn) { btn.disabled = false; btn.innerHTML = original; }

  if (!resp.ok || !data || data.ok !== true) {
    console.error("Erro add_page:", resp.status, data, text);
    setGlobalStatus(`Erro ao adicionar página. HTTP ${resp.status}. Trecho: ${snippet(text)}`, "err");
    return;
  }

  setGlobalStatus("Página adicionada. Recarregando...", "ok");
  window.location.reload();
}

async function deletePage(pageId) {
  const carrosselId = previewConfig.carouselId;
  if (!carrosselId) {
    setGlobalStatus("Não foi possível identificar o post.", "err");
    return;
  }

  if (!confirm("Remover esta página? Isso apagará também os slots/textos/uploads dela.")) {
    return;
  }

  const url = replaceCarouselAndPage(previewConfig.deletePageUrlTpl, carrosselId, pageId);
  if(!url){
    setGlobalStatus("URL inválida para remover página.", "err");
    return;
  }

  const { resp, data, text } = await postNoBody(url);

  if (!resp.ok || !data || data.ok !== true) {
    console.error("Erro delete_page:", resp.status, data, text);
    setGlobalStatus(`Não foi possível remover. HTTP ${resp.status}. Trecho: ${snippet(text)}`, "err");
    return;
  }

  setGlobalStatus("Página removida. Recarregando...", "ok");
  window.location.reload();
}

async function reorderPagesFromDOM() {
  const wrap = document.getElementById('sortable-pages');
  if (!wrap) return false;

  const carrosselId = previewConfig.carouselId;
  if (!carrosselId) return false;

  const url = replaceCarouselId(previewConfig.reorderPagesUrlTpl, carrosselId);
  if(!url) return false;

  const csrftoken = getCookie('csrftoken');

  const ids = Array.from(wrap.querySelectorAll('[data-page-id]'))
    .map(el => el.getAttribute('data-page-id'))
    .filter(Boolean);

  const fd = new FormData();
  ids.forEach(id => fd.append('ids[]', id));

  const resp = await fetch(url, {
    method: 'POST',
    body: fd,
    headers: {
      'X-CSRFToken': csrftoken,
      'X-Requested-With': 'XMLHttpRequest',
    },
    credentials: "same-origin",
  });

  const text = await resp.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { data = null; }

  if (!resp.ok || !data || data.ok !== true) {
    console.error('Erro reorder_pages:', resp.status, data, text);
    setGlobalStatus(`Não foi possível salvar a ordem. HTTP ${resp.status}. Trecho: ${snippet(text)}`, "err");
    return false;
  }

  return true;
}

(function initSortablePages(){
  const wrap = document.getElementById('sortable-pages');
  if (!wrap || typeof Sortable === 'undefined') return;

  new Sortable(wrap, {
    animation: 150,
    handle: '.drag-handle',
    onEnd: async function () {
      const ok = await reorderPagesFromDOM();
      if (ok) {
        setGlobalStatus("Ordem salva. Recarregando...", "ok");
        window.location.reload();
      }
    }
  });
})();

// =========================
// Miniaturas: refresh parcial
// =========================

async function atualizarMiniaturas() {
  try {
    const refreshUrl = new URL(window.location.href);
    refreshUrl.searchParams.set("_thumb_refresh", String(Date.now()));

    const response = await fetch(refreshUrl.toString(), {
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
      credentials: "same-origin",
      cache: "no-store",
    });
    const text = await response.text();
    const parser = new DOMParser();
    const doc = parser.parseFromString(text, 'text/html');

    const novaColuna = doc.querySelector('#col-imagens');
    const colunaAtual = document.querySelector('#col-imagens');

    if (novaColuna && colunaAtual) {
      colunaAtual.innerHTML = novaColuna.innerHTML;
    }
  } catch (e) {
    console.error('Erro ao atualizar miniaturas', e);
  }
}

function jumpToPage(pageNumberRaw) {
  const pageNumber = Number.parseInt(pageNumberRaw || "", 10);
  if (!Number.isInteger(pageNumber) || pageNumber <= 0) {
    return;
  }
  const pageCard = document.querySelector(`.js-page-card[data-page-number="${pageNumber}"]`);
  if (!pageCard) {
    setGlobalStatus(`Página ${pageNumber} não encontrada no editor.`, "err");
    return;
  }
  pageCard.scrollIntoView({ behavior: "smooth", block: "start" });
  pageCard.classList.add("is-target-page");
  window.setTimeout(() => {
    pageCard.classList.remove("is-target-page");
  }, 1500);
}

function initThumbnailNavigation() {
  const panel = document.getElementById("col-imagens");
  if (!panel || panel.dataset.navBound === "1") return;
  panel.dataset.navBound = "1";

  panel.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    if (target.closest(".thumb-open-link")) return;
    const item = target.closest(".thumb-item[data-page-number]");
    if (!item || !panel.contains(item)) return;
    jumpToPage(item.getAttribute("data-page-number"));
  });

  panel.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const target = event.target;
    if (!(target instanceof Element)) return;
    const item = target.closest(".thumb-item[data-page-number]");
    if (!item || !panel.contains(item)) return;
    event.preventDefault();
    jumpToPage(item.getAttribute("data-page-number"));
  });
}

// =========================
// Geração de imagens (staff)
// =========================

async function gerarImagemFromForm(btn){
  if (!btn || btn.dataset.busy === "1") {
    return false;
  }

  const originalLabel = btn.innerHTML;
  let generationOk = false;
  btn.dataset.busy = "1";
  btn.disabled = true;
  btn.setAttribute("aria-busy", "true");
  btn.innerHTML = '<span class="m3-btn-spinner me-1" aria-hidden="true"></span>Gerando...';

  try{
    if (window.requestAnimationFrame) {
      await new Promise((resolve) => window.requestAnimationFrame(() => resolve()));
    }
    const form = btn.closest("form");
    if(!form) return false;

    const genUrl = form.dataset.genUrl;
    if(!genUrl){
      setGlobalStatus("Form sem data-gen-url.", "err");
      return false;
    }

    // 1) salvar antes de gerar
    setGlobalStatus("Salvando antes de gerar imagem...", "busy", { sticky: true });
    const fdSave = new FormData(form);
    const saveUrl = form.dataset.saveUrl || form.action;

    const saved = await postForm(saveUrl, fdSave);
    const okSave = saved.resp.ok && saved.data && (saved.data.ok === true || saved.data.success === true);

    if(!okSave){
      console.error("Falha ao salvar antes de gerar:", saveUrl, saved.resp.status, saved.data, saved.text);
      const msg = saved.data?.error || saved.data?.detail || `Falha ao salvar. HTTP ${saved.resp.status}. Trecho: ${snippet(saved.text)}`;
      setGlobalStatus(msg, "err");
      return false;
    }

    // 2) gerar (mandar o FormData do form para manter compatibilidade com qualquer backend)
    setGlobalStatus("Gerando imagem...", "busy", { sticky: true });
    const fdGen = new FormData(form);

    const gen = await postForm(genUrl, fdGen);
    const okGen = gen.resp.ok && gen.data && (gen.data.ok === true || gen.data.success === true);

    if(!okGen){
      console.error("Erro ao gerar imagem:", genUrl, gen.resp.status, gen.data, gen.text);
      const msg = gen.data?.error || gen.data?.detail || `Falha ao gerar. HTTP ${gen.resp.status}. Trecho: ${snippet(gen.text)}`;
      setGlobalStatus(msg, "err");
      return false;
    }

    await atualizarMiniaturas();
    setGlobalStatus("Imagem gerada.", "ok");
    generationOk = true;
  } catch (err) {
    console.error(err);
    setGlobalStatus(`Erro ao gerar imagem: ${err.message || err}`, "err");
  } finally {
    btn.dataset.busy = "0";
    btn.disabled = false;
    btn.removeAttribute("aria-busy");

    if (generationOk) {
      btn.innerHTML = 'Imagem gerada';
      setTimeout(() => {
        if (btn.dataset.busy !== "1") {
          btn.innerHTML = originalLabel;
        }
      }, 1800);
    } else {
      btn.innerHTML = 'Falha ao gerar';
      setTimeout(() => {
        if (btn.dataset.busy !== "1") {
          btn.innerHTML = originalLabel;
        }
      }, 2400);
    }
  }
  return false; // CRÍTICO: evita submit padrão
}

async function gerarTodasImagens() {
  const btn = document.getElementById('btn-gerar-todas');
  if (!btn) return;

  const textoOriginal = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '<span class="m3-btn-spinner me-1" aria-hidden="true"></span>Gerando...';

  try{
    const forms = Array.from(document.querySelectorAll('form.js-page-form[data-gen-url]'));
    if(!forms.length){
      setGlobalStatus("Nenhuma página com data-gen-url encontrada.", "err");
      btn.disabled = false;
      btn.innerHTML = textoOriginal;
      return;
    }

    setGlobalStatus(`Gerando todas as imagens... (0/${forms.length})`, "busy", { sticky: true });
    let okCount = 0;
    const failures = [];

    for (let i = 0; i < forms.length; i++){
      const form = forms[i];
      const pageLabel = getPageLabel(form, i);

      // salvar
      setGlobalStatus(`(${i+1}/${forms.length}) Salvando ${pageLabel}...`, "busy", { sticky: true });
      const saveUrl = form.dataset.saveUrl || form.action;
      const fdSave = new FormData(form);
      const saved = await postForm(saveUrl, fdSave);
      const okSave = saved.resp.ok && saved.data && (saved.data.ok === true || saved.data.success === true);
      if(!okSave){
        console.error("Falha save:", saveUrl, saved.resp.status, saved.data, saved.text);
        failures.push(`${pageLabel} (falha ao salvar)`);
        continue;
      }

      // gerar
      setGlobalStatus(`(${i+1}/${forms.length}) Gerando ${pageLabel}...`, "busy", { sticky: true });
      const genUrl = form.dataset.genUrl;
      const fdGen = new FormData(form);
      const gen = await postForm(genUrl, fdGen);
      const okGen = gen.resp.ok && gen.data && (gen.data.ok === true || gen.data.success === true);
      if(!okGen){
        console.error("Falha gen:", genUrl, gen.resp.status, gen.data, gen.text);
        failures.push(`${pageLabel} (falha ao gerar)`);
        continue;
      }

      okCount += 1;
      await atualizarMiniaturas();
      setGlobalStatus(`Gerando todas as imagens... (${i+1}/${forms.length})`, "busy", { sticky: true });
    }

    if (failures.length) {
      setGlobalStatus(
        `Geração parcial: ${okCount}/${forms.length} concluídas. Falhas: ${failures.join(", ")}.`,
        "err"
      );
    } else {
      setGlobalStatus(`Geração concluída: ${okCount}/${forms.length} páginas.`, "ok");
    }
  } catch(e){
    console.error(e);
    setGlobalStatus(`Falha ao gerar todas: ${e.message || e}`, "err");
  } finally {
    btn.disabled = false;
    btn.innerHTML = textoOriginal;
  }
}

// =========================
// Publer (publicar)
// =========================

function initPubler(){
  const btn = document.getElementById("btn-send-publer");
  if (!btn) return;

  function csrfToken() {
    const m = document.cookie.match(/csrftoken=([^;]+)/);
    return m ? m[1] : "";
  }

  async function poll(jobId, workspaceId) {
    for (let i = 0; i < 60; i++) {
      const qs = new URLSearchParams({ job_id: jobId });
      if (workspaceId) qs.set("workspace_id", workspaceId);

      const r = await fetch(btn.dataset.jobUrl + "?" + qs.toString(), {
        credentials: "same-origin",
      });

      const text = await r.text();
      let j = null;
      try { j = JSON.parse(text); } catch (e) {}

      if (!r.ok) {
        setGlobalStatus(`Erro no job-status (${r.status}).`, "err");
        console.error("job-status HTTP error:", r.status, text);
        return;
      }

      if (!j || j.success === false) {
        setGlobalStatus((j && j.error) ? j.error : "Erro ao consultar status do job.", "err");
        console.error("job-status payload:", j, text);
        return;
      }

      const data = j.data || j.status?.data || j.status || j;
      const st = data?.status || data?.data?.status || data?.result?.status || "";

      if (st === "completed" || st === "complete") {
        setGlobalStatus("Publer: concluído.", "ok");
        return;
      }

      if (st === "failed") {
        setGlobalStatus("Publer: falhou.", "err");
        return;
      }

      setGlobalStatus("Publer: " + (st || "working"), "busy", { sticky: true });
      await new Promise(res => setTimeout(res, 1500));
    }
    setGlobalStatus("Publer: polling excedeu o limite.", "err");
  }

  btn.addEventListener("click", async () => {
    const original = btn.innerHTML;
    let keepUpdatedLabel = false;
    btn.disabled = true;
    btn.innerHTML = "Publicando...";
    setGlobalStatus("Enviando ao Publer (upload de mídias + criação do job)...", "busy", { sticky: true });

    const body = new URLSearchParams({
      mode: "draft",
      publish_now: "",
    });

    try {
      const r = await fetch(btn.dataset.sendUrl, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrfToken(),
          "X-Requested-With": "XMLHttpRequest",
          "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
        body: body.toString(),
        credentials: "same-origin",
      });

      const text = await r.text();
      let j = null;
      try { j = JSON.parse(text); } catch (e) {}

      if (!r.ok) {
        setGlobalStatus(`Erro ao enviar (${r.status}).`, "err");
        console.error("send HTTP error:", r.status, text);
        btn.disabled = false;
        btn.innerHTML = original;
        return;
      }

      if (!j || j.success === false) {
        setGlobalStatus((j && j.error) ? j.error : "Falha ao enviar ao Publer.", "err");
        console.error("send payload:", j, text);
        btn.disabled = false;
        btn.innerHTML = original;
        return;
      }

      const jobId =
        j.data?.job_id ||
        j.job_id ||
        j.job?.data?.job_id ||
        j.job?.job_id ||
        "";

      const workspaceId =
        j.workspace_id ||
        j.meta?.workspace_id ||
        j.job?.meta?.workspace_id ||
        "";

      setGlobalStatus("Job criado no Publer: " + (jobId || "(sem job_id no retorno)"), "ok");
      // Atualiza UI para indicar publicação e mudar o botão
      btn.innerHTML = "Publicar novamente";
      keepUpdatedLabel = true;
      const publerInfo = document.getElementById("publer-last-publish");
      if (publerInfo) {
        const now = new Date();
        const pad = (n) => String(n).padStart(2, "0");
        const stamp = `${pad(now.getDate())}/${pad(now.getMonth() + 1)}/${now.getFullYear()} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
        publerInfo.textContent = "Publicado em " + stamp;
        publerInfo.classList.remove("text-muted");
      }

      if (jobId) {
        await poll(jobId, workspaceId);
      }

    } catch (err) {
      setGlobalStatus("Erro JS ao enviar ao Publer.", "err");
      console.error(err);
    } finally {
      btn.disabled = false;
      if (!keepUpdatedLabel) {
        btn.innerHTML = original;
      }
    }
  });
}

// =========================
// Expor funções usadas no HTML
// =========================

window.addPage = addPage;
window.deletePage = deletePage;
window.saveAll = saveAll;
window.gerarTodasImagens = gerarTodasImagens;
window.gerarImagemFromForm = gerarImagemFromForm;

document.addEventListener("DOMContentLoaded", () => {
  initAutosave();
  initThumbnailNavigation();
  initPubler();
});
