"""Load orders_cleaned.csv into SQLite and verify SLA compliance with pandas."""
from pathlib import Path
import sqlite3
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
CSV_PATH = BASE_DIR / "orders_cleaned.csv"
DB_PATH = BASE_DIR / "qc.db"
SLA_MINUTES = 10


def main() -> None:
    df = pd.read_csv(CSV_PATH)

    # Rebuild the SQLite table from the CSV on every run for reproducibility.
    with sqlite3.connect(DB_PATH) as conn:
        df.to_sql("orders_cleaned", conn, if_exists="replace", index=False)

        sql_overall = pd.read_sql_query(
            """SELECT
                   COUNT(*) AS delivered_orders,
                   SUM(CASE WHEN delivery_minutes <= ? THEN 1 ELSE 0 END) AS compliant_orders,
                   ROUND(100.0 * SUM(CASE WHEN delivery_minutes <= ? THEN 1 ELSE 0 END) / COUNT(*), 2) AS compliance_pct
               FROM orders_cleaned
               WHERE LOWER(status) = 'delivered'""",
            conn,
            params=(SLA_MINUTES, SLA_MINUTES),
        )
        sql_city = pd.read_sql_query(
            """WITH cleaned AS (
                   SELECT CASE
                              WHEN LOWER(TRIM(city)) IN ('bangalore', 'bengaluru') THEN 'Bengaluru'
                              WHEN LOWER(TRIM(city)) = 'mumbai' THEN 'Mumbai'
                              ELSE TRIM(city)
                          END AS city,
                          delivery_minutes
                   FROM orders_cleaned
                   WHERE LOWER(status) = 'delivered'
               )
               SELECT city,
                      COUNT(*) AS delivered_orders,
                      SUM(CASE WHEN delivery_minutes <= ? THEN 1 ELSE 0 END) AS compliant_orders,
                      ROUND(100.0 * SUM(CASE WHEN delivery_minutes <= ? THEN 1 ELSE 0 END) / COUNT(*), 2) AS compliance_pct
               FROM cleaned
               GROUP BY city
               ORDER BY city""",
            conn,
            params=(SLA_MINUTES, SLA_MINUTES),
        )

    # Pandas calculations using the same denominator and SLA definition.
    delivered = df.loc[df["status"].str.lower().eq("delivered")].copy()
    delivered["compliant"] = delivered["delivery_minutes"].le(SLA_MINUTES)
    # Standardize city spelling, capitalization, and trailing spaces.
    delivered["city_clean"] = delivered["city"].astype(str).str.strip().str.lower().replace(
        {"bangalore": "bengaluru", "bengaluru": "bengaluru", "mumbai": "mumbai"}
    ).map({"bengaluru": "Bengaluru", "mumbai": "Mumbai"}).fillna(delivered["city"].astype(str).str.strip())

    pandas_overall = pd.DataFrame([{
        "delivered_orders": len(delivered),
        "compliant_orders": int(delivered["compliant"].sum()),
        "compliance_pct": round(100 * delivered["compliant"].mean(), 2),
    }])
    pandas_city = (
        delivered.groupby("city_clean", as_index=False)
        .agg(
            delivered_orders=("order_id", "size"),
            compliant_orders=("compliant", "sum"),
        )
        .sort_values("city_clean")
        .rename(columns={"city_clean": "city"})
        .reset_index(drop=True)
    )
    pandas_city["compliant_orders"] = pandas_city["compliant_orders"].astype(int)
    pandas_city["compliance_pct"] = (
        100 * pandas_city["compliant_orders"] / pandas_city["delivered_orders"]
    ).round(2)

    # Compare SQL and pandas outputs; fail loudly if any figure differs.
    pd.testing.assert_frame_equal(
        sql_overall.astype({"delivered_orders": "int64", "compliant_orders": "int64"}),
        pandas_overall.astype({"delivered_orders": "int64", "compliant_orders": "int64"}),
        check_dtype=False,
    )
    pd.testing.assert_frame_equal(sql_city, pandas_city, check_dtype=False)

    print("OVERALL COMPLIANCE — SQL")
    print(sql_overall.to_string(index=False))
    print("\nOVERALL COMPLIANCE — PANDAS")
    print(pandas_overall.to_string(index=False))
    print("\nCOMPLIANCE BY CITY — SQL (matches pandas)")
    print(sql_city.to_string(index=False))
    print("\nCOMPLIANCE BY CITY — PANDAS")
    print(pandas_city.to_string(index=False))
    print("\nSUCCESS: SQL and pandas overall and city figures agree.")
    print(f"SQLite database created at: {DB_PATH}")


if __name__ == "__main__":
    main()
