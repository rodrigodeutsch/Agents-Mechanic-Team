# Agents Mechanic Team

Um time de agentes automotivos no Claude, para quem quer respostas com checagem de fatos e consertar o próprio carro com confiança: preços no Brasil (FIPE, anúncios, peças), diagnóstico a partir de sintomas e códigos de falha, guias de reparo faça-você-mesmo com nível de segurança, plano de manutenção, checagem de usado antes da compra e documentação (IPVA, licenciamento, recall).

O motor (orquestrador, protocolo JSON, perfis de modelo, agentes sob demanda, testes offline) vem do [claude-agents-dev-team](https://github.com/rodrigodeutsch/claude-agents-dev-team). Escolhas de desenho e de fontes: `research/automotive-team-survey.md`.

## Como ele evita respostas inventadas

- **Carro primeiro.** Nada de diagnóstico, preço ou procedimento sem marca, modelo, ano, versão, motor, combustível, câmbio e km. Seus carros ficam em `config/garage.yaml` (fora do git), validados e copiados para `garage/<carro>/vehicle.md` a cada execução; para qualquer outro carro, o time pergunta em vez de chutar.
- **Todo fato é uma afirmação com fonte.** Os relatórios listam cada afirmação com tipo, fonte, nível da fonte (1 oficial ou da montadora, 2 confiável, 3 fórum) e confiança. O `orchestration/protocol.py` rejeita fonte sem nível, confiança alta sem fonte de nível 1, qualquer especificação (torque, capacidade, norma de fluido) sem fonte de nível 1, e fonte de nível 3 acima de confiança baixa. "Desconhecido" é uma resposta válida.
- **Um checador de fatos independente** reabre as fontes de toda especificação, procedimento, preço e afirmação legal antes de a resposta chegar a você. O `orchestration/verify_gate.py` impede que a execução termine antes disso; se o orquestrador encerrar mesmo assim, o `main.py` avisa que a resposta não foi verificada.
- **Níveis de segurança.** Verde, âmbar (ferramentas, cavaletes, especificações de nível 1) ou vermelho (airbag, alta tensão de híbridos e elétricos, linhas de combustível, gás do ar-condicionado, compressão de molas): no vermelho você recebe o risco e a indicação de um profissional, nunca o passo a passo, e o protocolo rejeita um relatório vermelho com passos.

## Quem fala com quem

```mermaid
flowchart LR
    H([Você]) <--> O[orchestrator]
    O -->|brief| M[mechanic]
    O -->|brief| P[price-analyst]
    O -.->|sob demanda| MP[maintenance-planner]
    O -.->|sob demanda| B[buying-inspector]
    O -.->|sob demanda| PA[paperwork-advisor]
    O -.->|sob demanda| VR[vehicle-registrar]
    M & P & MP & B & PA & VR -->|relatório com afirmações| O
    O -->|arquivos + ids das afirmações| F[fact-checker]
    F -->|apontamentos| O
    M & P & F -.-> T[(ferramentas: FIPE, NHTSA, DTC)]
    M -.->|opcional, só leitura| OBD[(adaptador OBD-II)]
```

Tudo passa pelo orquestrador: os agentes nunca chamam uns aos outros nem você. Briefs e relatórios são JSON estrito (`docs/protocol.md`).

## Agentes

| Agente | Faz | Modelo | Carrega | Escreve em |
|---|---|---|---|---|
| orchestrator | Triagem, roteamento, gates, resposta final no seu idioma | sonnet | sempre | `garage/*/vehicle.md` |
| mechanic | Diagnóstico, plano de testes, guias de reparo | sonnet | sempre | `garage/*/repairs/` |
| price-analyst | FIPE, anúncios comparáveis, faixa justa, preço de peças | haiku | sempre | `garage/*/prices/` |
| fact-checker | Confere cada afirmação na fonte | sonnet | sempre | nada |
| maintenance-planner | Plano de revisões e fluidos pelo manual do proprietário | haiku | sob demanda | `garage/*/maintenance/` |
| buying-inspector | Checagem de usado e motivos para desistir da compra | haiku | sob demanda | `garage/*/purchase/` |
| paperwork-advisor | IPVA, licenciamento, transferência, multas, recall | haiku | sob demanda | `garage/*/paperwork/` |
| vehicle-registrar | Cadastra seus carros por conversa e escreve a ficha técnica | haiku | sob demanda | `config/garage.yaml` (pela ferramenta), `garage/*/spec-sheet.md` |

Os agentes sob demanda só entram quando o pedido tem uma das palavras-chave deles, em português ou inglês (`on_demand` em `agents/<nome>/config.yaml`), ou com `--with <agente>`. Caminhos e gates: `workflows/automotive.md`.

## Adicionar um carro

Por conversa, sem editar YAML:

```bash
python orchestration/main.py -i "Quero adicionar meu carro: Onix 2020, 30.000 km, SP"
```

1. O `vehicle-registrar` pede só o que você sabe: marca, modelo, ano-modelo, km e UF (placa, chassi e tipo de uso são opcionais).
2. Ele busca as versões na FIPE. Se mais de uma servir, pergunta o que separa as candidatas (motor, câmbio, versão, combustível, geração, ou o que está escrito no CRLV ou na tampa traseira). Você responde no `>` e a conversa continua; uma linha vazia ou `sair` encerra.
3. Com a versão confirmada, ele grava o carro em `config/garage.yaml` pela `tools/garage_add.py`, que valida os campos, não sobrescreve um carro existente sem sua confirmação e preserva seus comentários e os outros carros.
4. Ele escreve a ficha técnica em `garage/<carro>/spec-sheet.md`: identificação (código FIPE, geração, motor, potência e torque), fluidos (óleo, arrefecimento, freio, câmbio), pneus, intervalos de manutenção, correia ou corrente e problemas conhecidos. Cada linha tem fonte e confiança; o que não tem fonte fica como "desconhecido". O checador de fatos confere a ficha antes da resposta.

Depois, todas as perguntas sobre esse carro já partem da ficha. O `-i` funciona em qualquer pergunta em que o time precise de mais dados.

## Ferramentas de dados

Os números vêm de ferramentas, não da memória do modelo. Cada uma imprime o JSON da fonte com a URL e o horário da consulta, para a afirmação poder citá-la. Só biblioteca padrão do Python; os agentes só podem rodar estas (`bash_allow`).

| Ferramenta | Fonte | Uso |
|---|---|---|
| `python3 tools/fipe.py search chevrolet onix 1.0`, `price`, `code`, `history` | API FIPE v2 (grátis; 500 consultas por dia, 1.000 com um `FIPE_API_TOKEN` gratuito) | Preço de referência do carro |
| `python3 tools/nhtsa.py recalls\|complaints MARCA MODELO ANO`, `vin CHASSI` | NHTSA (grátis, sem chave) | Recalls e reclamações do mercado americano como pista; decodificação de chassi |
| `python3 tools/dtc.py P0301` | Offline, estrutura SAE J2012 | O que cada caractere do código de falha significa; nunca a descrição |
| `python3 tools/garage_add.py SLUG campo=valor ...` | `config/garage.yaml` | Grava ou atualiza um carro seu com validação |

**OBD-II ao vivo (opcional).** Com um adaptador ELM327 e o [petrpatek/obd2-mcp-server](https://github.com/petrpatek/obd2-mcp-server), defina `OBD2_MCP_BIN` e `OBD2_MCP_MODE` (`--mock` ou `--ble`) e o mecânico lê códigos, freeze frame e dados ao vivo. Apagar códigos é uma escrita: o `orchestration/mcp_gate.py` bloqueia, a não ser que você rode com `--allow-write`. Sem as variáveis, o servidor fica de fora.

Recall, multas e restrições no Brasil exigem login gov.br (Portal de Serviços da Senatran ou o app Carteira Digital de Trânsito), então o time te passa os passos em vez de consultar sozinho.

## Uso

```bash
pip install -r orchestration/requirements.txt
python orchestration/main.py -i "Quero adicionar meu carro"   # cadastro por conversa (ou copie config/garage.example.yaml)
python orchestration/garage.py                      # valida, gera garage/<carro>/vehicle.md, lista o que falta
python orchestration/main.py "Meu carro mostra P0301 e treme em marcha lenta"   # usa o carro padrão
python orchestration/main.py "Quanto vale?" --car hilux                         # outro carro seu
python orchestration/main.py "Vale a pena este HB20 2019 por R$ 58 mil?" --no-car   # carro que não é seu
python orchestration/main.py --dry-run                      # agentes e modelos, sem chamar a API
python orchestration/main.py "..." --profile economy        # modelos mais baratos
python orchestration/main.py "..." --model mechanic=opus    # um agente mais forte
python -m unittest discover orchestration                   # testes offline, sem chave de API
python orchestration/evals.py --dry-run                     # casos de roteamento
```

## Estrutura

```
agents/<nome>/      CLAUDE.md (prompt) + config.yaml (modelo, ferramentas, limites, on_demand)
workflows/          automotive.md: caminhos, orçamento de chamadas, gates INTAKE / SAFETY / VERIFY
shared/             regras de evidência e segurança, formatos de brief e relatório, schemas JSON
tools/              fipe.py, nhtsa.py, dtc.py, garage_add.py
config/             models.yaml (perfis), mcp.yaml (OBD-II opcional), garage.yaml (seus carros, fora do git)
orchestration/      runner, protocolo, gates, evals, testes offline
garage/             seus carros (fora do git, exceto _template/)
research/           levantamento de fontes e escolhas de desenho
```

## Custo

Custo importa mais que velocidade: Sonnet só onde o julgamento importa (orquestrador, mecânico, checador de fatos), Haiku para consultas, Opus nunca por padrão. Perfis em `config/models.yaml`: `economy` (Haiku em tudo, menos o checador de fatos), `balanced` (padrão) e `max-quality` (Opus para orquestrador, mecânico e checador de fatos). Compare com `python orchestration/evals.py --profile economy --profile balanced`.

## Idioma

Este README é em português porque o projeto é para o Brasil. Código, prompts dos agentes, briefs, relatórios, commits e PRs continuam em inglês (`CLAUDE.md`); a resposta final do time segue o idioma da sua pergunta.
