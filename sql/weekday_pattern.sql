-- Average hospital-wide midnight census by day of the week (0 = Sunday).
WITH hospital AS (
    SELECT census_date, SUM(patients) AS patients
    FROM census_daily
    GROUP BY census_date
)
SELECT CAST(strftime('%w', census_date) AS INTEGER) AS weekday_number,
       CASE strftime('%w', census_date)
           WHEN '0' THEN 'Sunday' WHEN '1' THEN 'Monday' WHEN '2' THEN 'Tuesday'
           WHEN '3' THEN 'Wednesday' WHEN '4' THEN 'Thursday' WHEN '5' THEN 'Friday'
           ELSE 'Saturday'
       END AS weekday,
       ROUND(AVG(patients), 1) AS avg_census
FROM hospital
GROUP BY weekday_number, weekday
ORDER BY weekday_number;
