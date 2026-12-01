#!/usr/bin/env bash
# Trusted scenario sourced by the standalone catalog runner.
case ${BRONZE_TRIAL:-full} in
    full|objects|replay) ;;
    *) die 'unknown Bronze trial' ;;
esac
catalog_python writer writer.py load legacy 0 6
catalog_sample
catalog_python writer writer.py load legacy 6 9

if catalog_python writer writer.py load legacy 9 10 drop-ack; then
    die "expected the simulated lost acknowledgment"
else
    [[ $? == 75 ]] || die "the final append failed before the simulated lost acknowledgment"
fi
catalog_python writer writer.py retry legacy 9 10
catalog_sample

catalog_python reader reader.py legacy 0 6
catalog_python reader reader.py legacy 6 10 current

if [[ ${BRONZE_TRIAL:-full} != replay ]]; then
    writer_objects=$(catalog_python writer objects.py digest)
    printf '%s\n' "$writer_objects"
    reader_objects=$(catalog_python reader objects.py digest)
    printf '%s\n' "$reader_objects"
    [[ $(sed -n '/^Object digest /p' <<<"$writer_objects") == \
       "$(sed -n '/^Object digest /p' <<<"$reader_objects")" ]] ||
        die "writer and cold reader object digests differed"
    catalog_python reader objects.py deny
    catalog_sample
fi

if [[ ${BRONZE_TRIAL:-full} == full ]]; then
    for scenario_batch_count in s04-rollback:6 s05-b-abort:6 repeated-key:8 zero-payments:1; do
        bronze_case=${scenario_batch_count%:*}
        bronze_batches=${scenario_batch_count#*:}
        catalog_python writer writer.py load "$bronze_case" 0 "$bronze_batches"
        catalog_sample
        catalog_python reader reader.py "$bronze_case" 0 "$bronze_batches" current
    done
fi
echo 'Bronze fixture equality, committed lineage and retained cuts verified'
