# Simulação de Linha de Fábrica com SimPy

Este projeto implementa uma **PoC de simulação de produção industrial** utilizando **SimPy**, **Pandas** e **Matplotlib**. O objetivo é simular o comportamento diário de linhas de produção a partir de dados reais de uma planilha Excel, permitindo analisar capacidade produtiva, filas, backlog, utilização das linhas e nível de serviço.

A simulação utiliza dados históricos reais de produção por hora, família de produto, linha, LOB e quantidade produzida. A partir desses dados, o código cria perfis de produtos, perfis de linhas, monta um plano diário de produção e executa uma simulação de eventos discretos para representar o fluxo das unidades nas linhas da fábrica.

---

## Objetivo do projeto

O projeto tem como objetivo responder perguntas como:

- Quantas unidades planejadas foram concluídas no dia simulado?
- Quais linhas geraram maior backlog?
- Qual foi o nível de serviço da fábrica?
- Quais linhas ficaram mais ocupadas?
- Onde houve maior tempo médio de fila?
- Como a política de liberação de produção impacta o desempenho?
- Como o aumento ou redução da demanda afeta a operação?

Essa simulação pode apoiar análises de capacidade, planejamento de produção, identificação de gargalos e avaliação de cenários operacionais.

---

## Tecnologias utilizadas

- Python
- SimPy
- Pandas
- Matplotlib
- OpenPyXL
- Argparse
- Dataclasses
- JSON

---

## Estrutura geral da solução

O fluxo principal do código segue as seguintes etapas:

1. Leitura dos dados reais de produção no Excel.
2. Leitura da tabela de UPH, tempo de produção e headcount.
3. Limpeza e normalização dos dados.
4. Construção dos perfis de produtos.
5. Construção dos perfis das linhas produtivas.
6. Seleção de uma data real para simulação.
7. Criação de um plano diário de produção.
8. Execução da simulação com SimPy.
9. Cálculo das métricas da simulação.
10. Geração de arquivos CSV, JSON e gráficos.

---

## Arquivo de entrada esperado

Por padrão, o código espera encontrar o arquivo:

```bash
dados.xlsx
```

O caminho pode ser alterado pelo parâmetro `--excel-path`.

O arquivo Excel precisa conter:

### Aba de produção consolidada

Por padrão, o código procura a aba:

```text
TOTAL
```

Essa aba deve conter as seguintes colunas:

| Coluna | Descrição |
|---|---|
| LINE | Linha de produção |
| LOB | Linha de negócio ou grupo operacional |
| FAMILY | Família do produto |
| DIA | Data da produção |
| HORA | Hora da produção |
| TURNO | Turno produtivo |
| QTY | Quantidade produzida |
| QTY_FAIL | Quantidade com falha |

Caso a aba `TOTAL` não exista ou não esteja válida, o código tenta ler as abas mensais:

```text
Agosto
Setembro
Outubro
Novembro
```

---

### Aba de UPH

O código também espera uma aba chamada:

```text
TAbela UPH
```

Essa aba deve conter:

| Coluna | Descrição |
|---|---|
| FAMILY | Família do produto |
| LOB | Linha de negócio |
| LINE | Linha produtiva |
| UPH | Units per Hour, ou unidades por hora |
| TEMPO | Tempo médio de processamento |
| HC | Headcount associado |
| MIN_HC | Headcount mínimo, caso exista |

---

## Como instalar as dependências

Crie e ative um ambiente virtual:

```bash
python -m venv .venv
```

No Windows:

```bash
.venv\Scripts\activate
```

No Linux ou Mac:

```bash
source .venv/bin/activate
```

Instale as dependências:

```bash
pip install pandas matplotlib simpy openpyxl
```

---

## Como executar

Execução padrão:

```bash
python main.py
```

Nesse caso, o código irá:

- Ler o arquivo `dados.xlsx`;
- Selecionar automaticamente a última data disponível na base;
- Simular 2 turnos de 8 horas;
- Usar escala de demanda igual a 1.0;
- Salvar os resultados na pasta `outputs_v3`.

---

## Execução com parâmetros

Também é possível personalizar a execução:

```bash
python main.py \
  --excel-path dados.xlsx \
  --output-dir outputs_teste \
  --date 2024-11-30 \
  --demand-scale 1.2 \
  --shifts-per-day 2 \
  --hours-per-shift 8 \
  --max-wip-per-line 4 \
  --operators-per-concurrent-unit 8 \
  --release-policy spread
```

---

## Parâmetros disponíveis

| Parâmetro | Descrição | Valor padrão |
|---|---|---|
| `--excel-path` | Caminho do arquivo Excel com os dados reais | `dados.xlsx` |
| `--output-dir` | Pasta onde os resultados serão salvos | `outputs_v3` |
| `--date` | Data real que será usada como base da simulação | Última data disponível |
| `--demand-scale` | Multiplicador da demanda real | `1.0` |
| `--shifts-per-day` | Quantidade de turnos no dia | `2` |
| `--hours-per-shift` | Horas por turno | `8` |
| `--max-wip-per-line` | Limite máximo de unidades simultâneas por linha | `4` |
| `--operators-per-concurrent-unit` | Heurística para estimar capacidade de WIP a partir do HC | `8.0` |
| `--release-policy` | Política de liberação das unidades | `spread` |

---

## Políticas de liberação

O parâmetro `--release-policy` controla como as unidades entram na simulação.

### `spread`

Distribui a liberação das unidades ao longo do tempo disponível, considerando uma aproximação baseada em UPH.

Essa política representa uma produção mais controlada, em que as unidades são liberadas gradualmente para as linhas.

```bash
--release-policy spread
```

### `immediate`

Libera todas as unidades imediatamente para processamento.

Essa política força a fila logo no início da simulação e pode ser útil para testar capacidade máxima, gargalos e comportamento sob pressão.

```bash
--release-policy immediate
```

---

## Principais conceitos da simulação

### Linha de produção

Cada linha produtiva é representada como um recurso do SimPy:

```python
simpy.Resource(env, capacity=profile.max_wip)
```

A capacidade da linha é determinada pelo valor de `max_wip`, que representa quantas unidades podem estar em processamento simultaneamente.

---

### Unidade produzida

Cada unidade planejada entra na simulação com um registro próprio, contendo informações como:

- ID da unidade;
- linha;
- família;
- LOB;
- horário de liberação;
- horário de início;
- horário de conclusão;
- tempo em fila;
- tempo de setup;
- tempo de processamento;
- status final.

---

### Setup

O código usa uma regra simples para estimar o tempo de setup:

- Quando não existe LOB anterior: setup igual a 0;
- Quando o LOB é o mesmo: setup menor;
- Quando o LOB muda: setup maior.

Valores padrão:

```python
setup_time_same_lob_min = 5.0
setup_time_different_lob_min = 12.0
```

Essa regra é uma simplificação da PoC. Em uma versão futura, poderia ser substituída por uma matriz real de setup entre famílias, produtos ou LOBs.

---

### Tempo de processamento

O tempo de processamento é obtido preferencialmente pela tabela de UPH e tempo da planilha.

A prioridade é:

1. Usar `TEMPO`, caso exista e seja maior que zero;
2. Calcular a partir do `UPH`, usando `60 / UPH`;
3. Usar o perfil do produto;
4. Usar o valor padrão configurado.

---

### Variabilidade

O código adiciona variabilidade ao tempo de processamento usando uma distribuição normal:

```python
random.normalvariate(process_time_min, sigma)
```

A variabilidade é calculada a partir da oscilação da produção diária da família de produto.

Isso faz com que a simulação não seja totalmente determinística, aproximando melhor a realidade operacional.

---

## Arquivos gerados

Após a execução, os resultados são salvos na pasta configurada em `--output-dir`.

Por padrão:

```text
outputs_v3/
```

### Arquivos CSV

| Arquivo | Descrição |
|---|---|
| `01_real_hourly_production_clean.csv` | Base real de produção limpa e normalizada |
| `02_real_uph_clean.csv` | Tabela de UPH limpa e normalizada |
| `03_product_profiles_real.csv` | Perfis dos produtos/famílias |
| `04_line_profiles_real.csv` | Perfis das linhas produtivas |
| `05_daily_plan_real.csv` | Plano diário gerado a partir da data selecionada |
| `06_events_simpy_v3.csv` | Eventos individuais da simulação |
| `07_line_metrics_v3.csv` | Métricas consolidadas por linha |
| `08_summary_v3.csv` | Resumo geral da simulação |

---

### Arquivo JSON

| Arquivo | Descrição |
|---|---|
| `parameters_v3.json` | Parâmetros usados na execução |

---

### Gráficos

| Arquivo | Descrição |
|---|---|
| `top_20_familias_volume_real.png` | Gráfico das 20 famílias com maior volume real produzido |
| `concluidas_backlog_por_linha.png` | Gráfico de unidades concluídas e backlog por linha |

---

## Métricas calculadas

### Métricas por linha

O arquivo `07_line_metrics_v3.csv` contém métricas como:

| Métrica | Descrição |
|---|---|
| `line_id` | Identificador da linha |
| `max_wip` | Capacidade máxima simultânea da linha |
| `planned_units` | Quantidade planejada para a linha |
| `started_units` | Quantidade de unidades iniciadas |
| `completed_units` | Quantidade de unidades concluídas |
| `in_process_units` | Quantidade ainda em processamento ao final do período |
| `waiting_units` | Quantidade aguardando recurso |
| `not_released_units` | Quantidade ainda não liberada |
| `backlog_units` | Quantidade planejada, mas não concluída |
| `service_level` | Percentual de atendimento da linha |
| `utilization` | Utilização da capacidade disponível |
| `avg_queue_time` | Tempo médio em fila |
| `avg_flow_time` | Tempo médio total no sistema |
| `busy_time_total` | Tempo total ocupado da linha |

---

### Métricas gerais

O arquivo `08_summary_v3.csv` apresenta um resumo geral da simulação:

| Métrica | Descrição |
|---|---|
| `selected_date` | Data real usada como base |
| `available_minutes` | Minutos disponíveis no dia simulado |
| `release_policy` | Política de liberação usada |
| `demand_scale` | Escala de demanda aplicada |
| `planned_units` | Total planejado |
| `started_units` | Total iniciado |
| `completed_units` | Total concluído |
| `in_process_units` | Total em processamento |
| `waiting_units` | Total em fila |
| `not_released_units` | Total não liberado |
| `service_level` | Nível de serviço geral |
| `avg_utilization` | Utilização média das linhas |

---

## Exemplo de saída no terminal

Ao final da execução, o código imprime uma mensagem semelhante a:

```text
PoC v3 completed successfully.
Excel: dados.xlsx
Selected date: 2024-11-30
Outputs: outputs_v3
selected_date  available_minutes release_policy  demand_scale  planned_units  completed_units  service_level  avg_utilization
  2024-11-30               960         spread           1.0           1500             1420       0.946667         0.7821
```

---

## Como interpretar os resultados

### Service level

O `service_level` mostra a proporção da demanda planejada que foi concluída dentro do tempo disponível.

Exemplo:

```text
service_level = 0.90
```

Isso significa que 90% das unidades planejadas foram concluídas no dia simulado.

---

### Backlog

O `backlog_units` representa a quantidade de unidades que foram planejadas, mas não foram concluídas.

Um backlog alto pode indicar:

- Demanda acima da capacidade da linha;
- Tempo de processamento elevado;
- Setup excessivo;
- WIP baixo;
- Linha com gargalo;
- Política de liberação inadequada.

---

### Utilização

A métrica `utilization` mostra quanto da capacidade produtiva disponível foi usada.

Uma utilização muito baixa pode indicar ociosidade.

Uma utilização muito alta, próxima de 100%, pode indicar risco de gargalo, fila e baixa flexibilidade operacional.

---

### Tempo médio de fila

O `avg_queue_time` mostra quanto tempo, em média, as unidades aguardaram antes de começar o processamento.

Quanto maior esse valor, maior o acúmulo de unidades esperando recurso na linha.

---

## Exemplos de cenários

### Cenário com aumento de demanda em 20%

```bash
python main.py --demand-scale 1.2
```

Esse cenário permite avaliar se a fábrica conseguiria absorver um aumento de 20% na demanda diária.

---

### Cenário com redução de demanda em 20%

```bash
python main.py --demand-scale 0.8
```

Esse cenário permite observar o impacto de uma demanda menor sobre utilização, backlog e nível de serviço.

---

### Cenário com liberação imediata

```bash
python main.py --release-policy immediate
```

Esse cenário testa o comportamento das linhas quando toda a demanda entra no sistema logo no início.

---

### Cenário com maior WIP permitido

```bash
python main.py --max-wip-per-line 6
```

Esse cenário permite analisar se aumentar a capacidade simultânea das linhas reduz filas e backlog.

---

## Conclusão

Este projeto cria uma simulação de eventos discretos para representar o fluxo diário de produção em uma fábrica. A solução utiliza dados reais como base para construir perfis de produtos e linhas, simular o processamento das unidades e gerar indicadores úteis para análise operacional.

A PoC ajuda a identificar gargalos, estimar capacidade produtiva, comparar cenários e apoiar decisões sobre planejamento de produção, WIP, turnos, demanda e utilização das linhas.
