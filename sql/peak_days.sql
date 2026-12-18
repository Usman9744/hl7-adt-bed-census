-- The 10 busiest nights for the whole hospital, with the busiest ward on each night.
WITH hospital AS (
    SELECT census_date, SUM(patients) AS patients
    FROM census_daily
    GROUP BY census_date
),
ranked_wards AS (
    SELECT c.census_date, c.ward, c.patients,
           ROW_NUMBER() OVER (PARTITION BY c.census_date ORDER BY 1.0 * c.patients / w.beds DESC) AS rn
    FROM census_daily c
    JOIN ward w ON w.ward = c.ward
)
SELECT h.census_date,
       h.patients                        AS hospital_census,
       ROUND(100.0 * h.patients / (SELECT SUM(beds) FROM ward), 1) AS hospital_occupancy_pct,
       r.ward                            AS fullest_ward
FROM hospital h
JOIN ranked_wards r ON r.census_date = h.census_date AND r.rn = 1
ORDER BY h.patients DESC, h.census_date
LIMIT 10;
