"""Check that Spark can actually read and write Parquet on this machine.

Prints SPARK_OK / SPARK_PARQUET_OK and exits non-zero on failure.
Usage: python scripts/verify_env.py
"""

import shutil
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import config


def main() -> int:
    from pyspark.sql import SparkSession

    spark = (SparkSession.builder
             .master(config.SPARK_MASTER)
             .appName("airtrace-env-check")
             .config("spark.ui.enabled", "false")
             .config("spark.sql.shuffle.partitions", str(config.SPARK_SHUFFLE_PARTITIONS))
             .getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    tmp = config.PROJECT_ROOT / "data" / "_env_check_parquet"
    try:
        print("Spark version:", spark.version)
        print("Java:", spark.sparkContext._jvm.System.getProperty("java.version"))
        print("spark.range(10).count() =", spark.range(10).count())
        print("SPARK_OK")
        spark.range(100).repartition(2).write.mode("overwrite").parquet(str(tmp))
        n = spark.read.parquet(str(tmp)).count()
        assert n == 100, n
        print("Parquet round-trip rows:", n)
        print("SPARK_PARQUET_OK")
        return 0
    except Exception:
        traceback.print_exc()
        print("SPARK_PARQUET_FAILED - see docs/ENVIRONMENT_SETUP.md")
        return 1
    finally:
        spark.stop()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
