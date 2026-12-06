```sh
git clone https://github.com/mAE7777/admissible.git
cd admissible
corepack enable
corepack prepare pnpm@10.17.0 --activate
pnpm install --frozen-lockfile
uv sync --frozen --all-groups
pnpm dev
```

Open <http://127.0.0.1:5173>, or start the packaged app with `uvx --from . admissible serve` and open <http://127.0.0.1:8787>.
