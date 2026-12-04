#!/bin/sh
set -eu

cp /source/deploy/catalyst/main.py /source/deploy/catalyst/catalyst-config.json /bundle/
mkdir -p /bundle/app /bundle/samples /bundle/model /bundle/vendor
cp -R /source/app/. /bundle/app/
cp -R /app/samples/. /bundle/samples/
cp -L /app/model-cache/models--Qdrant--bge-small-en-v1.5-onnx-Q/snapshots/*/* /bundle/model/
for entry in /usr/local/lib/python3.11/site-packages/*; do
    case "$(basename "$entry")" in
        pip*|setuptools*|pkg_resources|uvicorn*|app|evals|policypilot-*|__pycache__) ;;
        *) cp -R "$entry" /bundle/vendor/ ;;
    esac
done
python -m pip install --no-cache-dir --target /bundle/vendor 'a2wsgi>=1.10,<2'
find /bundle/app /bundle/vendor -type f -name '*.pyc' -delete
