#!/bin/sh
# Makes deploy/vercel/out: the only files that go to Vercel. No .env, no data, no tests.
set -eu
cd "$(dirname "$0")/../.."
here=deploy/vercel
out=$here/out
mkdir -p "$out"
find "$out" -mindepth 1 -maxdepth 1 ! -name .vercel -exec rm -r {} + # .vercel names the project
mkdir "$out/agent" "$out/gateway"

pnpm --dir desk build
cp -R desk/dist "$out/public"
cp agent/*.py "$out/agent/"
cp -R agent/data "$out/agent/data" # tax rates, holidays and airports, not user data
cp gateway/__init__.py gateway/middleware.py "$out/gateway/"
cp $here/app.py $here/vercel.json $here/supabase-ca.crt "$out/"
echo 3.13 >"$out/.python-version"

uv export --frozen --quiet --no-dev --no-emit-project --no-hashes -o "$out/locked.txt"
uv pip compile --quiet --no-header --no-annotate --python-version 3.13 --python-platform linux \
	-c "$out/locked.txt" $here/requirements.in -o "$out/requirements.txt"
rm "$out/locked.txt"
