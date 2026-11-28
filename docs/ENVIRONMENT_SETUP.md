# Environment setup

## Current verified status

| Component | Version | Status |
|---|---|---|
| Java | OpenJDK 25.0.5 (`<JAVA_HOME>`) | working |
| Python | 3.14.6 | working |
| PySpark | 4.3.0 (bundled Hadoop client 3.5.0) | working; `spark.range(10).count()` = 10 |
| Spark Parquet | temporary round-trip outside the project | `SPARK_PARQUET_OK`, exit 0 |
| pandas / pyarrow / streamlit / plotly / matplotlib | 3.1.1 / 26.0.1 / 1.67.0 / 7.1.0 / 3.11.2 | installed |

From the project root, run:

```powershell
python -B scripts/verify_env.py
```

A passing run prints `SPARK_PARQUET_OK`. The environment verifier emits a
PySpark warning that pandas >= 3 is not yet fully supported and benign Java
incubator/package warnings; the measured count and Parquet round-trip still
succeeded. Exact fresh evidence is in `results/stage8_audit/`.

## Historical blocker: Spark file I/O before the environment repair

Earlier in the project, `spark.range(10).count()` worked but the first Parquet
write failed because `HADOOP_HOME` and `hadoop.home.dir` were unset. This is
historical troubleshooting, **not the current state and not a reason to modify
the approved project outputs**.

Spark on Windows may need Hadoop's `winutils.exe` and `hadoop.dll` for local file
I/O. They are not part of the PySpark wheel. The repair used the standard
community Hadoop 3.3.6 binaries under `<HADOOP_HOME>\bin` and a new process
environment; `verify_env.py` subsequently passed. Those binaries are machine
setup, not project deliverables.

If reproducing on another Windows machine, repeat the documented community
installation only if the verifier reports the same missing-Hadoop error:
`<HADOOP_HOME>\bin\winutils.exe` and `<HADOOP_HOME>\bin\hadoop.dll` from
`https://github.com/cdarlint/winutils/tree/master/hadoop-3.3.6/bin`, then set
`HADOOP_HOME` to that installation and add `%HADOOP_HOME%\bin` to `PATH` in a
fresh terminal. `src/etl_common.py` validates `HADOOP_HOME`; it uses `JAVA_HOME`
when set and otherwise derives it from `java` on `PATH`.
Apache does not publish official Windows binaries; the community build is the
usual source. WSL/Linux is an alternative that does not need winutils, but it was
not installed or used for the recorded project run.
