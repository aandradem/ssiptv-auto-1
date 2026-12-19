name: Gerar Sinopses (TMDb)

on:
  schedule:
    - cron: "0 6 * * *" # todo dia às 03:00 (horário de Brasília)
  workflow_dispatch:
    inputs:
      max_novos:
        description: "Máximo de novas sinopses por execução"
        required: false
        default: "200"

permissions:
  contents: write

jobs:
  sinopses:
    runs-on: ubuntu-latest
    timeout-minutes: 15

    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Configurar Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Rodar gerador de sinopses
        env:
          TMDB_API_KEY: ${{ secrets.TMDB_API_KEY }}
          M3U_FONTE_URL: ${{ secrets.M3U_FONTE_URL }}
          MAX_SINOPSES_RUN: ${{ inputs.max_novos || '200' }}
        run: python scripts/gerar_sinopses.py

      - name: Salvar cache/sinopses.json no repositório
        run: |
          if [ -n "$(git status --porcelain cache/sinopses.json)" ]; then
            git config user.name "github-actions[bot]"
            git config user.email "github-actions[bot]@users.noreply.github.com"
            git add cache/sinopses.json
            git commit -m "chore: atualiza cache/sinopses.json"
            git pull --rebase -X ours origin main || true
            git push
          else
            echo "Sem novas sinopses para commitar."
          fi
