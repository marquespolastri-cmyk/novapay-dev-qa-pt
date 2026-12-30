# CLAUDE.md · NovaPay Dev & QA

## A regra do dinheiro

> "Money is never a float." (Mei Chen, Engineering Manager, Payments)

- Todo valor de dinheiro é um **número inteiro de centavos**: `1059` significa $10.59.
- Nunca guarde nem some dinheiro como decimal (`10.59`) e nunca use `int(price * 100)`.
- Por quê (POLICY.md §4): o computador não guarda a maioria dos decimais exatamente; `10.59` vira
  `10.5899999...` e um centavo some.
- Preço chega como texto (`"10.59"`): converta o texto para centavos (`1059`) **primeiro**, depois faça a conta.

## Como rodar, testar e fazer o deploy

Sempre a partir da pasta do repo.

| O quê | Comando | O que toca |
|---|---|---|
| Rodar o app local | `novapay dev` (porta 3000, ou a próxima livre que ele mostrar; `--port N` para escolher). Abrir no HQ Preview | Nada na AWS: banco em memória, começa vazio toda vez |
| Rodar os testes | `python3 -m pytest app/tests` | Nada na AWS |
| Publicar | `novapay deploy`, **só depois do OK de um humano** e com os testes verdes | Empacota `app/` e atualiza a função `novapay-api` e as páginas ao vivo |
| Ver o app ao vivo | `novapay status` (endereço, se está rodando, custo, módulo carregado) | Só leitura; pode a qualquer hora |

- Se aparecer "No module named pytest": instalar uma vez com `pip install --user pytest` (ou `uv pip install pytest`).
- Cartão de teste: `4242 4242 4242 4242` (dinheiro falso, sem cobrança real).
- Código: API em `app/api/novapay_api.py`, dados em `app/api/store.py`, páginas em `app/web/`, testes em
  `app/tests/` (veja `app/README.md`).

## Regras do time

Resumo do `POLICY.md`; ele vale sempre. Se um pedido quebra uma regra: pare, diga qual e pergunte ao humano.

- **Onde trabalhar:** só recursos NovaPay (nome começa com `novapay-` ou tag `project=novapay`), só na região
  `us-east-1`. Não mexer na stack `novapay` nem na função `novapay-platform` (só ler).
- **Identidade e custos:** nunca criar usuários IAM ou access keys, nunca mudar `NovaPayAgent` / `NovaPayBoundary`,
  nunca mexer em billing, no orçamento de $50, Organizations ou configurações da conta.
- **Tags:** tudo o que for criado leva `project=novapay`, mais `managed-by=hand` se foi feito fora de código.
- **Segredos:** nunca mostrar senha, chave, token ou valor secreto (tela, arquivo, commit, PR, mensagem). Para
  checar, mostre só o **nome**. Achou um segredo por acaso: pare, não repita, avise o humano onde está.
- **Planeje e espere o OK:** listar → explicar → propor (o que muda, como verificar, como desfazer) → **esperar** →
  fazer um passo por vez → verificar com prova → registrar no `CLAUDE.md`. Ler é sempre permitido; mudar AWS, o app
  ou a branch main do repo nunca sem OK.
- **Só o humano digita** (com `!`): `novapay reset`, `novapay destroy`, `novapay handover`. O guard
  (`.claude/settings.json`) bloqueia esses e outros comandos; nunca tente contornar um bloqueio.
- **Quem aprova:** o humano no teclado dá todo OK. Código da aplicação e **qualquer mudança que toque dinheiro**
  (payments, refunds, payouts, ledger) = Mei Chen. Infra/pipelines = Luis Ortega. Servidor legado, alarmes,
  logs, on-call = Priya Raman. Segurança, acesso, algo público = Sam Okafor. Custo mensal = Rachel Kim.
  Arquitetura = Dana Brooks.
- **Algo errado:** "Access denied" em tudo → pare e avise. Não sabe se é da NovaPay → não é, pergunte.
  Humano travado → lembre que **Esc** para o agente e uma nova sessão no HQ começa do zero.
- **Ticket primeiro:** Um ticket vai para specs/ antes de qualquer código, e o trabalho está pronto quando todas as checagens Done when estiverem marcadas.
  Motivo: o ticket escrito diz o que é "pronto" antes de começar, e assim ninguém constrói a coisa errada nem para no meio.
- **Request id nos reembolsos:** Todo reembolso leva um request id, e o mesmo request id nunca reembolsa duas vezes.
  Motivo: um clique duplo ou um pedido repetido pela rede não pode devolver o mesmo dinheiro duas vezes (specs/refunds-ticket.md:7, 20-22).
