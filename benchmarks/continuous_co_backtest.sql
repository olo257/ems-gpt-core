-- Read-only MariaDB benchmark; select the EMS-GPT database first.
-- Edit the three local-time bounds in bounds to replay a fixed interval.
-- Default: 14 closed days, first/second cohorts split one week ago.
-- Fixed historical reference weights 50/25/25, as in the default Core config.
-- Results are conditional on published CO windows and available observations.
-- Overlapping 48 h targets are repeated prediction/measurement pairs, NOT
-- independent measurements or unique consumed energy. No claims about SOC.
WITH bounds AS (
    SELECT CAST(CURRENT_DATE - INTERVAL 14 DAY AS DATETIME) first_origin,
           CAST(CURRENT_DATE - INTERVAL 7 DAY AS DATETIME) split_origin,
           CAST(CURRENT_DATE AS DATETIME) end_at
), history AS (
    SELECT slot_start t,local_day,actual_recorded_at rec,actual_heating_consumed_kwh y
    FROM ems_gpt_slots CROSS JOIN bounds
    WHERE local_day>=DATE(first_origin)-INTERVAL 28 DAY AND slot_start<end_at
      AND actual_recorded_at>=slot_start+INTERVAL 15 MINUTE AND actual_mode='OBSERVED'
      AND plan_published=1 AND heat_pump_window=1 AND execution_reason LIKE 'CORE_TELEMETRY_%'
      AND actual_heating_consumed_kwh>=0
), origins AS (
    SELECT t origin FROM history CROSS JOIN bounds
    WHERE t>=first_origin AND t<=end_at-INTERVAL 48 HOUR
      AND MINUTE(t)=0 AND MOD(HOUR(t),6)=0
), features AS (
    SELECT o.origin,
        COUNT(CASE WHEN h.t>=o.origin-INTERVAL 6 HOUR THEN 1 END) n6,
        COUNT(*) n24,MAX(h.t) latest,
        AVG(CASE WHEN h.t>=o.origin-INTERVAL 6 HOUR THEN h.y END) m6,
        AVG(h.y) m24,
        COUNT(CASE WHEN h.t>=o.origin-INTERVAL 2 HOUR AND h.y>=.02 THEN 1 END) n2,
        AVG(CASE WHEN h.t>=o.origin-INTERVAL 2 HOUR AND h.y>=.02 THEN h.y END) m2
    FROM origins o JOIN history h
      ON h.t>=o.origin-INTERVAL 24 HOUR AND h.t<o.origin AND h.rec<=o.origin
    GROUP BY o.origin
), predictions AS (
    SELECT f.*,h.t,h.y,DATE(h.t) target_day
    FROM features f JOIN history h ON h.t>=f.origin AND h.t<f.origin+INTERVAL 48 HOUR
    WHERE f.n6>=22 AND f.n24>=87 AND f.latest>=f.origin-INTERVAL 30 MINUTE AND f.m24>0
), origin_days AS (
    SELECT DISTINCT origin,target_day FROM predictions
), baseline AS (
    SELECT d.origin,d.target_day,
        AVG(CASE WHEN DATEDIFF(d.target_day,h.local_day) BETWEEN 1 AND 7 THEN h.y END) a7,
        AVG(CASE WHEN DATEDIFF(d.target_day,h.local_day) BETWEEN 1 AND 14 THEN h.y END) a14,
        AVG(CASE WHEN DATEDIFF(d.target_day,h.local_day) BETWEEN 1 AND 28 THEN h.y END) a28
    FROM origin_days d JOIN history h
      ON h.local_day>=DATE(d.origin)-INTERVAL 28 DAY AND h.local_day<DATE(d.origin)
      AND h.rec<=d.origin AND h.y>.02
    GROUP BY d.origin,d.target_day
), scored AS (
    SELECT IF(p.origin<bounds.split_origin,'EARLIER','LATER') cohort,
        CASE WHEN p.t<p.origin+INTERVAL 6 HOUR THEN '0-6'
             WHEN p.t<p.origin+INTERVAL 24 HOUR THEN '6-24' ELSE '24-48' END horizon,
        p.origin,p.y,
        CASE WHEN p.n2>=4 AND p.target_day=DATE(p.origin) THEN p.m2
             ELSE .5*b.a7+.25*b.a14+.25*b.a28 END old_p,
        p.m24+(p.m6-p.m24)*GREATEST(0,1-TIMESTAMPDIFF(MINUTE,p.origin,p.t)/720.0) new_p
    FROM predictions p JOIN baseline b ON p.origin=b.origin AND p.target_day=b.target_day
    CROSS JOIN bounds
    WHERE b.a7 IS NOT NULL AND b.a14 IS NOT NULL AND b.a28 IS NOT NULL
)
SELECT cohort,horizon,COUNT(DISTINCT origin) issues,COUNT(*) pairs,
    ROUND(SUM(y),3) actual_kwh,ROUND(SUM(old_p),3) old_kwh,ROUND(SUM(new_p),3) new_kwh,
    ROUND(100*SUM(ABS(old_p-y))/NULLIF(SUM(y),0),2) old_wape,
    ROUND(100*SUM(ABS(new_p-y))/NULLIF(SUM(y),0),2) new_wape,
    ROUND(AVG(ABS(old_p-y)),4) old_mae,ROUND(AVG(ABS(new_p-y)),4) new_mae
FROM scored
GROUP BY cohort,horizon
ORDER BY cohort,FIELD(horizon,'0-6','6-24','24-48');
