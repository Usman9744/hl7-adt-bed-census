-- Average and peak midnight occupancy per ward, as a share of its beds.
SELECT w.ward,
       w.name,
       w.beds,
       ROUND(AVG(c.patients), 1)                     AS avg_midnight_census,
       MAX(c.patients)                               AS peak_census,
       ROUND(100.0 * AVG(c.patients) / w.beds, 1)    AS avg_occupancy_pct,
       SUM(CASE WHEN c.patients >= 0.9 * w.beds THEN 1 ELSE 0 END) AS days_at_90pct_or_more
FROM census_daily c
JOIN ward w ON w.ward = c.ward
GROUP BY w.ward, w.name, w.beds
ORDER BY avg_occupancy_pct DESC;
