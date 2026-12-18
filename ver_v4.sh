#!/bin/sh
# Abre o programa com as telas novas do design v4 (preview).
cd "$(dirname "$0")" && PYTHONPATH="app:geometria" exec ~/miniforge3/envs/openbim/bin/python -m openbim_app "$@"
