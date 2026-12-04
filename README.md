# Simulador de Flexibilidade Operativa

Aplicação em Python para analisar a flexibilidade operativa de sistemas de
geração e executar o modelo de otimização. A interface interativa é feita com
Streamlit; os dados de entrada são fornecidos pelo usuário em planilhas Excel.

## Requisitos

- Python instalado e disponível no `PATH`.
- Um solver SCIP compatível com a versão instalada de `PySCIPOpt`.
- As dependências listadas em `requirements.txt`.

No Windows, crie e ative um ambiente virtual e instale as dependências:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

`PySCIPOpt` depende do SCIP. Consulte a documentação do pacote caso a instalação
falhe no seu sistema operacional ou versão do Python.

## Executar a aplicação

```powershell
streamlit run app.py
```

Na aplicação, carregue as duas planilhas Excel necessárias:

1. **Planilha do sistema**, com as abas `CONFIG`, `UTE`, `UHE`, `UHE_AFL`,
   `WIND`, `DBAR`, `DLIN`, `LOAD_DIST` e `GEN_BUSES`.
2. **Planilha de séries de carga**, com uma aba para o cenário selecionado
   (por exemplo, `P05_Carga`, `P50_Carga`, `P95_Carga`, `Maior_Renovavel`,
   `Menor_Renovavel` ou `Maior_Rampa`). As séries devem conter as colunas
   `carga_bruta_escalada` e `carga_liq_escalada`.

O aplicativo valida os dados carregados antes de executar a otimização. Os
arquivos de dados e resultados locais não fazem parte deste repositório; use
somente planilhas que você tenha autorização para utilizar e compartilhar.

## Execução por linha de comando

`main.py` executa a heurística iterativa e `data/system_builder.py` usa, por
padrão, planilhas locais em `data/system_builder_template.xlsx` e
`data/Semanas_Representativas_48horas_corrigida.xlsx`. Esse arquivo de séries é
gerado por `data/dados_sin.py` a partir da planilha local do sistema. Os
arquivos Excel são ignorados pelo Git. Coloque suas próprias planilhas nesses
caminhos ou adapte a chamada para fornecer caminhos adequados antes de
executar esses fluxos.

`main(2).py` executa o upper layer e avalia cinco portfólios no lower layer
para os cenários e valores de alpha configurados no próprio script.

## Dados, resultados e publicação

Planilhas Excel, arquivos CSV, imagens, PDFs e HTMLs de saída são ignorados pelo
Git para evitar a publicação acidental de dados de pesquisa ou resultados.
Scripts e documentação continuam versionados. Revise cuidadosamente todo
arquivo que decidir adicionar manualmente.

Este projeto ainda não declara uma licença. Antes de publicar o repositório
como público, escolha uma licença apropriada e confirme que você tem os direitos
necessários sobre o código e os dados que vier a incluir.
