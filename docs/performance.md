# Продуктивність

## Індекс для запиту пунктів плану

**Запит.** `GET /api/v1/plans/{id}/workouts?date_from=…&date_to=…` — пункти
одного плану за діапазоном дат, сортування за датою, перша сторінка:

```sql
SELECT id, plan_id, scheduled_on, activity, status
FROM planned_workouts
WHERE plan_id = :plan_id AND scheduled_on BETWEEN :date_from AND :date_to
ORDER BY scheduled_on, id
LIMIT 20;
```

**Чому без індексу повільно.** `plan_id` — зовнішній ключ, але PostgreSQL не
створює індексів на зовнішні ключі автоматично. Без індексу база читає всю
таблицю й відкидає рядки інших планів.

**Індекс.** Складений `(plan_id, scheduled_on)` у міграції `0003`: перший
стовпець звужує пошук до одного плану, другий — до діапазону дат.

**Вимір.** `python scripts/explain_index.py` — 200 000 пунктів у 5 000 планах,
`EXPLAIN (ANALYZE, BUFFERS)`, медіана 7 запусків, PostgreSQL 17 у Docker.

| | Без індексу | З індексом |
|---|---|---|
| Спосіб доступу | Parallel Seq Scan | Bitmap Index Scan |
| Відкинуто фільтром | 99 993 рядки на кожен із 2 процесів | 0 |
| Прочитано сторінок (buffers) | 1 711 | 17 |
| Час виконання (медіана) | 11,970 мс | 0,084 мс |

Прискорення — **×142**, і воно зростатиме з обсягом: без індексу час лінійний
від кількості всіх пунктів у базі, з індексом — залежить лише від кількості
пунктів одного плану.

План без індексу (скорочено):

```
Limit (actual time=8.964..11.931 rows=14)
  -> Gather Merge
       -> Sort  Sort Key: scheduled_on, id
            -> Parallel Seq Scan on planned_workouts
                 Filter: (scheduled_on >= '2026-03-01' AND scheduled_on <= '2026-06-30'
                          AND plan_id = 2500)
                 Rows Removed by Filter: 99993
                 Buffers: shared hit=1667
Execution Time: 11.970 ms
```

План з індексом (скорочено):

```
Limit (actual time=0.034..0.037 rows=14)
  -> Sort  Sort Key: scheduled_on, id
       -> Bitmap Heap Scan on planned_workouts
            -> Bitmap Index Scan on ix_planned_workouts_plan_id_scheduled_on
                 Index Cond: (plan_id = 2500 AND scheduled_on >= '2026-03-01'
                              AND scheduled_on <= '2026-06-30')
                 Buffers: shared hit=3
Execution Time: 0.082 ms
```

Тією ж міграцією додано індекс `plan_members (athlete_id)`: первинний ключ
`(plan_id, athlete_id)` не допомагає шукати плани спортсмена, бо індекс
працює лише з першого стовпця, а саме цей пошук виконує умова видимості
планів для спортсмена.
