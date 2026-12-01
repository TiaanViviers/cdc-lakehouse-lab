#!/usr/bin/env bash
# Trusted scenario sourced by the standalone catalog runner.
transaction_scenario=$CATALOG_SCENARIO_DIR
bronze_scenario="$CATALOG_REPO_DIR/tests/integration/bronze-loader"

export CATALOG_SCENARIO_DIR="$bronze_scenario"
BRONZE_TRIAL=replay source "$bronze_scenario/run.sh"
before_bronze=$(catalog_python reader reader.py legacy 9 10 current)
before_bronze_cuts=$(sed -n '/^Cut /p' <<<"$before_bronze")
[[ $(wc -l <<<"$before_bronze_cuts") == 2 ]] || die 'expected one retained and one current Bronze cut'

export CATALOG_SCENARIO_DIR="$transaction_scenario"
source "$transaction_scenario/run.sh"

export CATALOG_SCENARIO_DIR="$bronze_scenario"
after_bronze=$(catalog_python reader reader.py legacy 9 10 current)
after_bronze_cuts=$(sed -n '/^Cut /p' <<<"$after_bronze")
[[ $after_bronze_cuts == "$before_bronze_cuts" ]] || die 'Bronze cuts changed during transaction probes'
printf 'Independent Bronze reads before and after transaction probes matched\n%s\n' "$after_bronze"
export CATALOG_SCENARIO_DIR="$transaction_scenario"
