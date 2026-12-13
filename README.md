# Catálogo House Imóveis

Todo dia às 6h (horário de Brasília) o GitHub roda `varredura.py`, que lê as listagens de venda e aluguel de houseimoveis.imb.br e publica a lista em `docs/`:

- `docs/index.html`: página simples com foto, preço, dados, descrição e link de cada imóvel (o link que vai no Lemify)
- `docs/imoveis.md`: a mesma lista em Markdown
- `docs/estado.json`: a lista do dia, usada para saber o que entrou, saiu ou mudou de preço

Para rodar na hora: aba **Actions** → **Atualizar catálogo de imóveis** → **Run workflow**.

Se o site bloquear, ou se a leitura vier muito menor que a do dia anterior, a execução para e a lista anterior continua no ar (o GitHub avisa por e-mail).
