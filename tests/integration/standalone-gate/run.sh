#!/usr/bin/env bash
# Trusted scenario sourced by the standalone catalog runner.
gate_scenario=$CATALOG_SCENARIO_DIR
gate_bronze="$CATALOG_REPO_DIR/tests/integration/bronze-loader"
export CATALOG_SCENARIO_DIR="$CATALOG_REPO_DIR/tests/integration/ducklake-maintenance"
# This scenario owns the fresh catalog and loads the legacy Bronze fixture.
MAINTENANCE_BRONZE_TRIAL=objects source "$CATALOG_SCENARIO_DIR/run.sh"

export CATALOG_SCENARIO_DIR="$gate_bronze"
gate_before=$(catalog_python reader reader.py legacy 0 10 current)
printf 'M3 Bronze after matched restore\n%s\n' "$gate_before"

export CATALOG_SCENARIO_DIR="$CATALOG_REPO_DIR/tests/integration/ducklake-transactions"
source "$CATALOG_SCENARIO_DIR/run.sh"

export CATALOG_SCENARIO_DIR="$gate_bronze"
gate_after=$(catalog_python reader reader.py legacy 0 10 current)
[[ $(sed -n '/^Cut /p' <<<"$gate_before") == "$(sed -n '/^Cut /p' <<<"$gate_after")" ]] ||
    die 'Bronze cuts changed during transaction probes'
printf 'M3 Bronze after transaction probes\n%s\n' "$gate_after"
export CATALOG_SCENARIO_DIR="$gate_scenario"
echo 'M3 integrated runtime assertions passed'
