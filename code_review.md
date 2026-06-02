# Огляд коду: Проблеми та Рекомендації

## 🔴 КРИТИЧНІ ПРОБЛЕМИ

### 1. **Невикористана змінна `df_points` з form індексами**
- **Де**: Після `df_points = add_form_indices(df_points)` (строка ~40)
- **Проблема**: Ти додаєш до `df_points` колонки `HLTV_form`, `Valve_form`, `Combined_form`, але потім ніколи їх не використовуєш
- **Вплив**: Ці form індекси ніколи не впливають на рейтинги або прогнози
- **Рекомендація**: 
  - Або видали це обчислення (якщо воно не потрібне)
  - Або додай form до `Points_Rating` при розрахунку, наприклад:
    ```python
    df_team_points["Combined_form"] = df_points["Combined_form"]
    df_team_points["Points_Rating"] = (hltv_norm + valve_norm) / 2 + df_points["Combined_form"] * 0.2
    ```

### 2. **Невикористані діагностичні дані**
- **Де**: `df_buckets`, `df_all`, `global_stats_diag`, `full_sum`, `full_total`, `full_rate`, `full_coeff` (строки ~72-88)
- **Проблема**: Це дані для діагностики/дебага, які ніколи не використовуються
- **Рекомендація**: 
  - Або видали (якщо для аналізу не потрібні)
  - Або експортуй у окремий файл для аналізу (наприклад `debug_diagnostics.xlsx`)

### 3. **Невикористана колонка `pick_rate` в `map_stats`**
- **Де**: Строка ~108 (формування map_stats з pick_rate і ban_rate)
- **Проблема**: `pick_rate` і `ban_rate` обчислюються в агрегації, але потім не використовуються нігде
- **Використання тільки**: `pb_stats` - але це **перший** записаний Pick/Ban, а не середнє значення
- **Рекомендація**: 
  - Видали `pick_rate`, `ban_rate` з агрегації (не використовуються)
  - Або інтегруй їх у `Advanced_Map_Strength` формулу (якщо хочеш враховувати pick/ban історію)

---

## 🟡 ЛОГІЧНІ НЕСОСТИКОВКИ

### 4. **Конфлікт Pick/Ban обчислень**
- **Де**: Строки ~108-118
  ```python
  map_stats = clean_df.groupby(["Team", "Map"]).agg(
      pick_rate = ('Pick', 'mean'),  # ← Середнє значення
      ban_rate = ('Ban', 'mean')
  )
  
  pb_stats = df_maps_s1.groupby(["Team", "Map"])[["Pick", "Ban"]].first()  # ← ПЕРШЕ значення!
  map_stats = map_stats.merge(pb_stats, ...)  # ← Перезаписуємо
  ```
- **Проблема**: 
  - `pick_rate` обчислює **середнє** Pick/Ban по всіх топах
  - `pb_stats` берет **перше** значення (зазвичай Top5)
  - Потім у формулі `Advanced_Map_Strength` використовуються значення з `pb_stats`, а не `pick_rate/ban_rate`
  - Це логічно непослідовно
- **Рекомендація**: Вирішити, що використовувати:
  - Для послідовності: видали `pick_rate`, `ban_rate` з першої агрегації
  - Або: видали `pb_stats` merge і використовуй `pick_rate`, `ban_rate` замість цього

### 5. **Дублювання Pick/Ban колонок після merge**
- **Де**: Після `pb_stats` merge (строка ~113)
- **Проблема**: Можуть з'явитися колонки `Pick_x`, `Pick_y` (тобто `Pick_x` з map_stats агрегації, `Pick_y` з pb_stats)
- **Рекомендація**: Явно вказувати, які колонки брати:
  ```python
  pb_stats = df_maps_s1.groupby(["Team", "Map"])[["Pick", "Ban"]].first().reset_index()
  pb_stats = pb_stats.rename(columns={"Pick": "Pick_first", "Ban": "Ban_first"})
  map_stats = map_stats.merge(pb_stats, on=["Team", "Map"], how="left")
  # Тепер явно: map_stats["Pick_first"], map_stats["Ban_first"]
  ```

---

## 🟠 ПОТЕНЦІЙНІ ПРОБЛЕМИ

### 6. **`calculate_roster_stability_coeff` некоректно обробляє порожні дані**
- **Де**: Строки ~213-260
- **Проблема**: 
  - Якщо `df_roster_change` містить NaN у колонках `Days_Since_Join` або `Maps_Played`, функція буде краш з помилкою типу
  - Немає перевірки на NaN перед використанням `latest_change`
- **Рекомендація**: 
  ```python
  def calculate_roster_stability_coeff(team, df_roster_change):
      team_changes = df_roster_change[df_roster_change["Team"] == team].copy()
      if team_changes.empty:
          return 1.0
      
      latest_change = team_changes.iloc[0]
      
      # Додай перевірку на NaN
      if pd.isna(latest_change.get("Days_Since_Join")) or pd.isna(latest_change.get("Maps_Played")):
          return 1.0
      
      days_since = int(latest_change["Days_Since_Join"])
      maps_played = int(latest_change["Maps_Played"])
      # ... залишок коду
  ```

### 7. **Невикористана змінна `df_live_results` в основному блоці**
- **Де**: Строки ~316-340 (читання Live_Results)
- **Проблема**: 
  - `df_live_results` фільтрується та використовується в `update_map_strength_from_live_results`
  - Але після цього змінна ніколи не використовується знову
  - На кінці коду ти експортуєш `Live_Results_Cycle_1.xlsx` з новими прогнозами, але не порівнюєш їх з фактичними результатами з `df_live_results`
- **Рекомендація**: Якщо хочеш отримати статистику точності прогнозів, додай:
  ```python
  if not df_live_results.empty:
      accuracy = calculate_prediction_accuracy(df_debug_probs, df_live_results)
      print(f"✓ Точність прогнозів: {accuracy:.2%}")
  ```

### 8. **Потенційна помилка в `prob_dict` при відсутніх матчах**
- **Де**: Строки ~353-361
- **Проблема**: 
  ```python
  diff = row["Advanced_Map_Strength"] - map_stats[(map_stats["Team"] == opp) & (map_stats["Map"] == row["Map"])]["Advanced_Map_Strength"].values
  diff = diff[0] if len(diff) > 0 else 0
  ```
  - Якщо опонент ніколи не грав на цій карті, `Advanced_Map_Strength` = 0 (з fill_value при reindex)
  - Це може привести до некоректних ймовірностей (ви вважаєте, що команда, яка ніколи не грала на карті, має рейтинг 0)
- **Рекомендація**: 
  - Додай перевірку на NaN або пуста строка перед обчисленням diff
  - Або замість 0 використовуй **нейтральний рейтинг** (середнє значення карти по всіх командах)

### 9. **Невикористаний параметр `format_type` у `simulate_monte_carlo`**
- **Де**: Строка ~429
- **Проблема**: 
  ```python
  if not format_type:
      format_type = row.get("Format", "BO3").upper()
  ```
  - `format_type` передається як параметр, але якщо його немає, береться з `row["Format"]`
  - Це може привести до несправних результатів, якщо в `row` немає колонки `Format`
- **Рекомендація**: 
  ```python
  def simulate_monte_carlo(row, format_type=None, num_simulations=10000):
      if format_type is None:
          format_type = row.get("Format", "BO3").upper()
  ```

### 10. **Дублювання коду в BO3 та BO5 veto логіці**
- **Де**: Функція `make_veto_tables` (строки ~189-239)
- **Проблема**: BO3 і BO5 мають дуже схожу логіку (ban → remove, pick → remove, etc.)
- **Рекомендація**: Створи допоміжну функцію:
  ```python
  def create_veto_sequence(team_A, team_B, avail, sequence):
      """
      sequence = [("ban", team_A), ("ban", team_B), ("pick", team_A), ("pick", team_B), ...]
      """
      result = {}
      for action, team in sequence:
          if action == "ban":
              map_choice = execute_first_ban(team, avail) if not result else get_worst_map(team, avail)
          elif action == "pick":
              opponent = team_B if team == team_A else team_A
              map_choice = get_best_pick(team, opponent, avail)
          
          result[f"{action}_{team}"] = map_choice
          safe_remove(avail, map_choice)
      
      return result, avail[0] if avail else "Unknown"
  ```

---

## 🟢 ПОЗИТИВНІ АСПЕКТИ

✅ Правильна обробка NaN у Live_Results (строка ~314)  
✅ Безпечне видалення з списку через `safe_remove` функцію  
✅ Перевірка на порожній DataFrame перед експортом  
✅ Коректна логіка BO1 veto  

---

## 📋 РЕЗЮМЕ ДІЙ

| # | Проблема | Пріоритет | Тип |
|---|----------|----------|-----|
| 1 | Form індекси не використовуються | Середній | Невикористаний код |
| 2 | Діагностичні дані не експортуються | Низький | Оптимізація |
| 3 | Конфлікт pick_rate / pb_stats | **ВИСОКИЙ** | Логічна помилка |
| 4 | Дублювання Pick/Ban колонок | Середній | Потенціальна помилка |
| 5 | NaN обробка в calculate_roster_stability_coeff | **ВИСОКИЙ** | Краш |
| 6 | Невикористаний df_live_results | Низький | Неповнота |
| 7 | Advanced_Map_Strength = 0 для невідіграних мап | Середній | Логічна помилка |
| 8 | Формат_type обробка | Низький | Потенціальна помилка |
| 9 | Дублювання veto логіки | Низький | Техдолг |

