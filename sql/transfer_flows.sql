-- Patient transfers between wards and how long patients stayed before moving.
WITH ordered AS (
    SELECT visit_number, ward, end_reason, hours,
           LEAD(ward) OVER (PARTITION BY visit_number ORDER BY start_time) AS next_ward
    FROM bed_stay
)
SELECT ward                     AS from_ward,
       next_ward                AS to_ward,
       COUNT(*)                 AS transfers,
       ROUND(AVG(hours), 1)     AS avg_hours_before_transfer,
       ROUND(MIN(hours), 1)     AS min_hours,
       ROUND(MAX(hours), 1)     AS max_hours
FROM ordered
WHERE end_reason = 'TRANSFER'
GROUP BY ward, next_ward
ORDER BY transfers DESC;
