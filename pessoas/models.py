from django.db import models

# MODELOS AUTO-GERADOS para o app 'pessoas'.
# Cobrem 100% das colunas do catálogo para importação fiel.
# Ajustes finos (FKs, choices, unique_together) podem ser feitos depois, em migrações separadas.

class CadPessoa(models.Model):
    categoria = models.BigIntegerField(null=True, blank=True)  # smallint
    celular = models.CharField(max_length=255, null=True, blank=True)  # char
    cep = models.CharField(max_length=255, null=True, blank=True)  # varchar
    cidade = models.CharField(max_length=255, null=True, blank=True)  # char
    classe = models.CharField(max_length=255, null=True, blank=True)  # char
    cliente = models.BigIntegerField(null=True, blank=True)  # smallint
    codigo = models.BigIntegerField(null=True, blank=True)  # int
    complemento = models.CharField(max_length=255, null=True, blank=True)  # varchar
    contato = models.CharField(max_length=255, null=True, blank=True)  # varchar
    contato_telefone = models.CharField(max_length=255, null=True, blank=True)  # varchar
    cpf_cnpj = models.CharField(max_length=255, null=True, blank=True)  # varchar
    data_cadastro = models.DateTimeField(null=True, blank=True)  # datetime
    data_nascimento = models.DateTimeField(null=True, blank=True)  # datetime
    email = models.CharField(max_length=255, null=True, blank=True)  # varchar
    endereco = models.CharField(max_length=255, null=True, blank=True)  # char
    estado = models.CharField(max_length=255, null=True, blank=True)  # char
    estado_civil = models.CharField(max_length=255, null=True, blank=True)  # varchar
    fisica_juridica = models.BigIntegerField(null=True, blank=True)  # smallint
    fornecedor = models.BigIntegerField(null=True, blank=True)  # smallint
    nacionalidade = models.CharField(max_length=255, null=True, blank=True)  # varchar
    nivel = models.BigIntegerField(null=True, blank=True)  # smallint
    nome = models.CharField(max_length=255, null=True, blank=True)  # char
    outras_informacoes = models.TextField(null=True, blank=True)  # text
    ramo = models.CharField(max_length=255, null=True, blank=True)  # char
    rgie = models.CharField(max_length=255, null=True, blank=True)  # varchar
    sigla = models.CharField(max_length=255, null=True, blank=True)  # varchar
    telefones = models.CharField(max_length=255, null=True, blank=True)  # varchar
    update_data_hora = models.DateTimeField(null=True, blank=True)  # datetime
    vinculo = models.CharField(max_length=255, null=True, blank=True)  # varchar
    class Meta:
        db_table = 'cad_pessoa'
        managed = True  # troque para False se apontar para tabelas existentes

class EquipePessoa(models.Model):
    update_data_hora = models.DateTimeField(null=True, blank=True)  # datetime
    update_usuario = models.BigIntegerField(null=True, blank=True)  # int
    id_equipe_agenda = models.BigIntegerField(null=True, blank=True)  # int
    id_pessoa = models.BigIntegerField(null=True, blank=True)  # int
    pode_atribuir = models.BigIntegerField(null=True, blank=True)  # smallint
    id_funcao = models.BigIntegerField(null=True, blank=True)  # int
    class Meta:
        db_table = 'equipe_pessoa'
        managed = True  # troque para False se apontar para tabelas existentes

class Usuario(models.Model):
    id_usuario = models.BigIntegerField(null=True, blank=True)  # smallint
    inativo = models.BigIntegerField(null=True, blank=True)  # smallint
    nome = models.CharField(max_length=255, null=True, blank=True)  # char
    pessoa_agenda = models.BigIntegerField(null=True, blank=True)  # int
    update_data_hora = models.DateTimeField(null=True, blank=True)  # datetime
    usr_centro_custo = models.BigIntegerField(null=True, blank=True)  # int
    acesso_ultimo_valido = models.DateTimeField(null=True, blank=True)  # datetime
    class Meta:
        db_table = 'usuario'
        managed = True  # troque para False se apontar para tabelas existentes
