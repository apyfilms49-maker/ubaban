import pandas as pd
import numpy as np
import itertools

# === Читання вхідних даних ===
file_name = "IEM_Cologne_2026.xlsx"
df_points = pd.read_excel(file_name, sheet_name="Points")
df_maps_s1 = pd.read_excel(file_name, sheet_name="Stage1")

# --- Normalization ---
def normalize(s):
    return (s - s.min()) / (s.max() - s.min())

hltv_norm = normalize(df_points["HLTV_points"])
valve_norm = normalize(df_points["Valve_points"])

def compute_form_index(points_now, weekly_points, alpha=0.5):
    weekly_points = list(weekly_points)
    deltas = [np.log(points_now if points_now > 0 else 0.1) - np.log(p if p > 0 else 0.1) for p in weekly_points]
    weights = [alpha * (1-alpha)**i for i in range(len(deltas))]
    norm_sum = sum(weights)
    form_index = np.sum([d*w for d, w in zip(deltas, weights)]) / (norm_sum if norm_sum>0 else 1)
    return form_index

def add_form_indices(df, alpha=0.5):
    hltv_cols = [col for col in df.columns if col.startswith("HLTV_points_") and col != "HLTV_points"]
    valve_cols = [col for col in df.columns if col.startswith("Valve_points_") and col != "Valve_points"]
    df['HLTV_form'] = [
        compute_form_index(row['HLTV_points'], [row[c] for c in hltv_cols], alpha=alpha)
        for idx, row in df.iterrows()
    ]
    df['Valve_form'] = [
        compute_form_index(row['Valve_points'], [row[c] for c in valve_cols], alpha=alpha)
        for idx, row in df.iterrows()
    ]
    df['Combined_form'] = 0.5 * (df['HLTV_form'] + df['Valve_form'])
    return df

df_points = add_form_indices(df_points)

df_team_points = pd.DataFrame({
    "Team": df_points["Team"],
    "Points_Rating": (hltv_norm + valve_norm) / 2,
    "HLTV_form": df_points["HLTV_form"],
    "Valve_form": df_points["Valve_form"],
    "Combined_form": df_points["Combined_form"]
})

# --- Обробка Maps, з "plug" для відсутніх топів та нормалізованим рейтингом ---

categories = ["Top5", "Top10", "Top20", "Top30", "Top50", "All"]
df_maps_s1["Top"] = pd.Categorical(df_maps_s1["Top"], categories=categories, ordered=True)
df_sortedmaps = df_maps_s1.sort_values(by=["Team", "Map", "Top"])

diff_data = df_sortedmaps.groupby(["Team", "Map"])[["Win", "Lose"]].diff()
clean_df = df_sortedmaps.copy()
clean_df[["Win", "Lose"]] = diff_data
clean_df["Win"] = clean_df["Win"].fillna(df_sortedmaps["Win"])
clean_df["Lose"] = clean_df["Lose"].fillna(df_sortedmaps["Lose"])
clean_df["Total"] = clean_df["Win"] + clean_df["Lose"]

teams = clean_df['Team'].unique()
maps = clean_df['Map'].unique()
tops = clean_df['Top'].cat.categories

mux = pd.MultiIndex.from_product([teams, maps, tops], names=('Team','Map','Top'))
clean_df = clean_df.set_index(['Team','Map','Top']).reindex(mux, fill_value=0).reset_index()

# --- Глобальні коефіцієнти складності для використання нижче ---
global_stats = clean_df.groupby('Top', observed=False)[['Win', 'Lose']].sum()
global_stats['Total'] = global_stats['Win'] + global_stats['Lose']
global_stats['Global_Rate'] = global_stats['Win'] / global_stats['Total']
global_stats["Coeff"] = 1 / global_stats["Global_Rate"]

clean_df = clean_df.merge(global_stats["Coeff"], on="Top")
clean_df["Weighted_Win"] = clean_df["Win"] * clean_df["Coeff"]
clean_df["Weighted_Total"] = clean_df["Total"] * clean_df["Coeff"]

# --- WINRATE для кожного Top: якщо не грали — 0, бо Total=0 ---
clean_df["Bucket_Winrate"] = clean_df.apply(
    lambda row: row["Win"]/row["Total"] if row["Total"] > 0 else 0, axis=1
)
clean_df["Bucket_WeightedWinrate"] = clean_df.apply(
    lambda row: row["Weighted_Win"]/row["Weighted_Total"] if row["Weighted_Total"] > 0 else 0, axis=1
)

# --- ФІНАЛЬНИЙ РЕЙТИНГ КАРТИ (по всіх топах, навіть де не грали) ---
map_stats = clean_df.groupby(["Team", "Map"]).agg(
    avg_bucket_winrate = ('Bucket_Winrate', 'mean'),             # простий winrate по всіх топах
    avg_weighted_winrate = ('Bucket_WeightedWinrate', 'mean'),   # winrate з урахуванням складності
    pick_rate = ('Pick', 'mean'),
    ban_rate = ('Ban', 'mean')
).reset_index()

# Ти можеш для основних розрахунків використовувати саме avg_weighted_winrate:
map_stats["Map_Final_Rating"] = map_stats["avg_weighted_winrate"]

# --- Advanced Map Strength (з середнім Pick/Ban) ---
map_stats["Advanced_Map_Strength"] = (
    map_stats["Map_Final_Rating"] * 0.8
    + map_stats["pick_rate"] * 0.1
    - map_stats["ban_rate"] * 0.1
)

# Видали невикористані колонки
map_stats = map_stats.drop(columns=["pick_rate", "ban_rate", "avg_bucket_winrate"])

# --- Генерація списку команд / мап ---
MAP_POOL = ["Mirage", "Inferno", "Nuke",
            "Ancient", "Anubis", "Dust2", "Overpass"]
all_teams = map_stats["Team"].unique()

# --- Перма-бани ---

# 1. Обчислюємо загальну кількість матчів для кожної Team/Map по ВСІХ топах
total_by_team_map = clean_df.groupby(["Team", "Map"])["Total"].sum().reset_index()
total_by_team_map.columns = ["Team", "Map", "Total_AllTops"]

# 2. Приєднуємо до map_stats
map_stats = map_stats.merge(total_by_team_map, on=["Team", "Map"], how="left")
map_stats["Total_AllTops"] = map_stats["Total_AllTops"].fillna(0)

# 3. Визначаємо перма-бани: карти, які не грали ніде
permaban_list = []
for team in all_teams:
    team_data = map_stats[map_stats["Team"] == team]
    unplayed_maps = team_data[team_data["Total_AllTops"] == 0]["Map"].tolist()
    if unplayed_maps:
        permaban = unplayed_maps
        reason = "0 matches ever played"
    else:
        permaban = None
        reason = "No strict permaban (all maps played). Deferring to rating."
        
    permaban_list.append({
        "Team": team, 
        "Permaban_Map": permaban, 
        "Ban_Reason": reason
    })

teams_permabans = pd.DataFrame(permaban_list)

rating_dict = {
    (row["Team"], row["Map"]): row["Advanced_Map_Strength"] 
    for _, row in map_stats.iterrows()
}
ban_dict = dict(zip(teams_permabans["Team"], teams_permabans["Permaban_Map"]))

def get_worst_map(team, available_maps):
    for m in available_maps:
        if (team, m) not in rating_dict:
            return m  
    worst_map = None
    min_rating = 2
    for m in available_maps:
        rating = rating_dict.get((team, m))
        if rating < min_rating:
            min_rating = rating
            worst_map = m
            
    return worst_map if worst_map else available_maps[0]

def get_best_pick(team_picking, team_enemy, available_maps):
    best_pick = None
    max_diff = -1
    for m in available_maps:
        diff = rating_dict.get((team_picking, m), -1) - rating_dict.get((team_enemy, m), -1)
        if diff > max_diff:
            max_diff = diff
            best_pick = m
    return best_pick if best_pick else available_maps[0]


def execute_first_ban(team, available_maps):
    pref_ban = ban_dict.get(team)
    # Підтримка багатьох перма-банів як список, або одного мапу як str
    if isinstance(pref_ban, list):
        for m in pref_ban:
            if m in available_maps:
                return m
                
    # Пропускається, бо None — це не рядок
    elif isinstance(pref_ban, str):
        if pref_ban in available_maps:
            return pref_ban
            
    # Код автоматично переходить сюди, якщо у команди немає пермабану (None)!
    # Вона просто забанить карту з найменшим Advanced_Map_Strength
    return get_worst_map(team, available_maps)

# === Формування Veto для кожного BO формату ===
def safe_remove(avail, m):
    try:
        if m in avail:
            avail.remove(m)
    except Exception:
        pass

def make_veto_tables(all_teams, MAP_POOL):
    veto_bo1, veto_bo3, veto_bo5 = [], [], []

    for team_A, team_B in itertools.combinations(all_teams, 2):
        # --- Best of 1 ---
        avail_bo1 = MAP_POOL.copy()
        ban1_A = execute_first_ban(team_A, avail_bo1)
        safe_remove(avail_bo1, ban1_A)
        ban2_A = get_worst_map(team_A, avail_bo1)
        safe_remove(avail_bo1, ban2_A)
        ban1_B = execute_first_ban(team_B, avail_bo1)
        safe_remove(avail_bo1, ban1_B)
        ban2_B = get_worst_map(team_B, avail_bo1)
        safe_remove(avail_bo1, ban2_B)
        ban3_B = get_worst_map(team_B, avail_bo1)
        safe_remove(avail_bo1, ban3_B)
        ban3_A = get_worst_map(team_A, avail_bo1)
        safe_remove(avail_bo1, ban3_A)
        decider_bo1 = avail_bo1[0] if avail_bo1 else "Unknown"
        veto_bo1.append({
            "Team_A": team_A,
            "Team_B": team_B,
            "Ban1_A": ban1_A,
            "Ban2_A": ban2_A,
            "Ban1_B": ban1_B,
            "Ban2_B": ban2_B,
            "Ban3_B": ban3_B,
            "Ban3_A": ban3_A,
            "Decider": decider_bo1
        })

        # --- Best of 3 ---
        avail_bo3 = MAP_POOL.copy()
        b1_A_bo3 = execute_first_ban(team_A, avail_bo3)
        safe_remove(avail_bo3, b1_A_bo3)
        b1_B_bo3 = execute_first_ban(team_B, avail_bo3)
        safe_remove(avail_bo3, b1_B_bo3)
        p1_A_bo3 = get_best_pick(team_A, team_B, avail_bo3)
        safe_remove(avail_bo3, p1_A_bo3)
        p1_B_bo3 = get_best_pick(team_B, team_A, avail_bo3)
        safe_remove(avail_bo3, p1_B_bo3)
        b2_A_bo3 = get_worst_map(team_A, avail_bo3)
        safe_remove(avail_bo3, b2_A_bo3)
        b2_B_bo3 = get_worst_map(team_B, avail_bo3)
        safe_remove(avail_bo3, b2_B_bo3)
        decider_bo3 = avail_bo3[0] if avail_bo3 else "Unknown"
        veto_bo3.append({
            "Team_A": team_A,
            "Team_B": team_B,
            "Ban_A": b1_A_bo3,
            "Ban_B": b1_B_bo3,
            "Pick_A": p1_A_bo3,
            "Pick_B": p1_B_bo3,
            "Ban2_A": b2_A_bo3,
            "Ban2_B": b2_B_bo3,
            "Decider": decider_bo3
        })

        # --- Best of 5 ---
        avail_bo5 = MAP_POOL.copy()
        b1_A_bo5 = execute_first_ban(team_A, avail_bo5)
        safe_remove(avail_bo5, b1_A_bo5)
        b1_B_bo5 = execute_first_ban(team_B, avail_bo5)
        safe_remove(avail_bo5, b1_B_bo5)
        p1_A_bo5 = get_best_pick(team_A, team_B, avail_bo5)
        safe_remove(avail_bo5, p1_A_bo5)
        p1_B_bo5 = get_best_pick(team_B, team_A, avail_bo5)
        safe_remove(avail_bo5, p1_B_bo5)
        p2_A_bo5 = get_best_pick(team_A, team_B, avail_bo5)
        safe_remove(avail_bo5, p2_A_bo5)
        p2_B_bo5 = get_best_pick(team_B, team_A, avail_bo5)
        safe_remove(avail_bo5, p2_B_bo5)
        decider_bo5 = avail_bo5[0] if avail_bo5 else "Unknown"
        veto_bo5.append({
            "Team_A": team_A,
            "Team_B": team_B,
            "Ban_A": b1_A_bo5,
            "Ban_B": b1_B_bo5,
            "Map1": p1_A_bo5,
            "Map2": p1_B_bo5,
            "Map3": p2_A_bo5,
            "Map4": p2_B_bo5,
            "Map5": decider_bo5
        })
    return veto_bo1, veto_bo3, veto_bo5

# --- Читаємо Roster_Change ---
df_roster_change = pd.read_excel(file_name, sheet_name="Roster_Change")
df_roster_change["Date"] = pd.to_datetime(df_roster_change["Date"], format="%d.%m.%Y")
df_roster_change["Days_Since_Join"] = (pd.Timestamp.now() - df_roster_change["Date"]).dt.days

def calculate_roster_stability_coeff(team, df_roster_change):
    team_changes = df_roster_change[df_roster_change["Team"] == team].copy()
    
    if team_changes.empty:
        return 1.0
    
    latest_change = team_changes.iloc[0]
    
    days_since = latest_change["Days_Since_Join"]
    maps_played = latest_change["Maps_Played"]
    
    # Адаптаційний коефіцієнт за часом
    if days_since <= 14:
        time_coeff = 0.80
    elif days_since <= 28:
        time_coeff = 0.88
    elif days_since <= 42:
        time_coeff = 0.94
    elif days_since <= 60:
        time_coeff = 0.97
    else:
        time_coeff = 1.0
    
    # Реальність: Судимо по результатах
    old_team_rating = latest_change["Team_Rating_Before"]
    new_team_rating = latest_change["Team_Rating_Now"]
    
    # team_diff у відсотках від старого рейтингу
    team_diff_percent = (new_team_rating - old_team_rating) / old_team_rating
    
    # Коефіцієнт впевненості (на основі maps_played)
    if maps_played <= 5:
        confidence = 0.50
    elif maps_played <= 10:
        confidence = 0.75
    elif maps_played <= 20:
        confidence = 0.90
    else:
        confidence = 1.0
    
    # Судимо по team_diff_percent
    if team_diff_percent > 0.05:
        impact_coeff = 1.0 + (team_diff_percent * 0.7 * confidence)
    elif team_diff_percent > 0.02:
        impact_coeff = 1.0 + (team_diff_percent * 0.5 * confidence)
    elif team_diff_percent > -0.02:
        impact_coeff = 1.0 - (abs(team_diff_percent) * 0.3 * confidence)
    elif team_diff_percent > -0.05:
        impact_coeff = 0.98 + (team_diff_percent * 0.5 * confidence)
    else:
        impact_coeff = 0.95 + (team_diff_percent * 0.7 * confidence)
    
    final_coeff = time_coeff * impact_coeff
    final_coeff = max(0.70, min(1.20, final_coeff))
    
    return final_coeff

# Застосовуємо коефіцієнт до кожної команди
df_team_points["Roster_Stability_Coeff"] = df_team_points["Team"].apply(
    lambda t: calculate_roster_stability_coeff(t, df_roster_change)
)

# Коригуємо Points_Rating з урахуванням всіх факторів
# Points_Rating (базовий) + Combined_form + Roster_Stability
df_team_points["Points_Rating_Adjusted"] = (
    df_team_points["Points_Rating"] * 0.6 +
    df_team_points["Combined_form"] * 0.2 +
    (df_team_points["Roster_Stability_Coeff"] - 0.70) / 0.50 * 0.2  # нормалізація до [0, 1]
)

# ========================================
# 🔥 LIVE RESULTS - ОНОВЛЕННЯ РЕЙТИНГІВ
# ========================================

def update_map_strength_from_live_results(map_stats, df_live_results, speed=0.1):
    """
    Оновлює Advanced_Map_Strength на основі Live_Results
    
    Формат Live_Results:
    Team_A | Team_B | Map | Predicted_Result_A (%) | Predicted_Result_B (%) | Actual_Result (1=A win, 0=B win)
    """
    map_stats_updated = map_stats.copy()
    
    if df_live_results.empty:
        return map_stats_updated
    
    for _, result in df_live_results.iterrows():
        team_a = result["Team_A"]
        team_b = result["Team_B"]
        map_name = result["Map"]
        predicted_a = result["Predicted_Result_A"] / 100
        predicted_b = result["Predicted_Result_B"] / 100
        actual_result = result["Actual_Result"]  # 1 = Team_A вигра, 0 = Team_B вигра
        
        # Пропускаємо порожні результати
        if pd.isna(actual_result) or actual_result == "":
            continue
        
        actual_result = int(actual_result)
        
        # Для Team_A
        actual_a = actual_result
        delta_a = actual_a - predicted_a
        
        mask_a = (map_stats_updated["Team"] == team_a) & (map_stats_updated["Map"] == map_name)
        if mask_a.any():
            idx_a = map_stats_updated[mask_a].index[0]
            old_strength_a = map_stats_updated.loc[idx_a, "Advanced_Map_Strength"]
            new_strength_a = old_strength_a + speed * delta_a
            new_strength_a = max(-1, min(2, new_strength_a))
            map_stats_updated.loc[idx_a, "Advanced_Map_Strength"] = new_strength_a
            print(f"✓ {team_a} - {map_name}: {old_strength_a:.4f} → {new_strength_a:.4f} (Δ: {delta_a:+.2f})")
        
        # Для Team_B
        actual_b = 1 - actual_result
        delta_b = actual_b - predicted_b
        
        mask_b = (map_stats_updated["Team"] == team_b) & (map_stats_updated["Map"] == map_name)
        if mask_b.any():
            idx_b = map_stats_updated[mask_b].index[0]
            old_strength_b = map_stats_updated.loc[idx_b, "Advanced_Map_Strength"]
            new_strength_b = old_strength_b + speed * delta_b
            new_strength_b = max(-1, min(2, new_strength_b))
            map_stats_updated.loc[idx_b, "Advanced_Map_Strength"] = new_strength_b
            print(f"✓ {team_b} - {map_name}: {old_strength_b:.4f} → {new_strength_b:.4f} (Δ: {delta_b:+.2f})")
    
    return map_stats_updated


# 🔥 Читаємо Live_Results з окремого файлу (якщо він є)
live_results_file = "Live_Results_Cycle_0.xlsx"  # 🔥 ЗМІНЮЙ ЦЕ ІМЕННЯ, ЯКЩО ПОТРІБНО

try:
    df_live_results = pd.read_excel(live_results_file, sheet_name="Sheet1")
    
    # Фільтруємо лише заповнені результати
    df_live_results = df_live_results[df_live_results["Actual_Result"].notna() & (df_live_results["Actual_Result"] != "")]
    
    if not df_live_results.empty:
        print(f"\n=== ОНОВЛЕННЯ РЕЙТИНГІВ З {live_results_file} ===\n")
        map_stats = update_map_strength_from_live_results(map_stats, df_live_results, speed=0.1)
        print(f"\n✓ Оновлено {len(df_live_results)} матчів\n")
    else:
        print(f"⚠️ Файл {live_results_file} знайдено, але результатів не заповнено\n")
        df_live_results = pd.DataFrame()
except FileNotFoundError:
    print(f"⚠️ Файл {live_results_file} не знайдено, використовуємо вихідні рейтинги\n")
    df_live_results = pd.DataFrame()
except Exception as e:
    print(f"⚠️ Помилка при читанні {live_results_file}: {e}\n")
    df_live_results = pd.DataFrame()

veto_bo1, veto_bo3, veto_bo5 = make_veto_tables(all_teams, MAP_POOL)
df_veto_bo1 = pd.DataFrame(veto_bo1)
df_veto_bo3 = pd.DataFrame(veto_bo3)
df_veto_bo5 = pd.DataFrame(veto_bo5)

def clean_val(v):
    if isinstance(v, (list, tuple, np.ndarray)):
        return str(v[0]) if len(v) > 0 else "Unknown"
    return str(v)

prob_dict = {}
for _, row in map_stats.iterrows():
    for opp in all_teams:
        if opp == row["Team"]:
            continue
        
        # Беремо Advanced_Map_Strength опонента, або 0 якщо не грав
        opp_match = map_stats[(map_stats["Team"] == opp) & (map_stats["Map"] == row["Map"])]
        if not opp_match.empty:
            strength_B = opp_match["Advanced_Map_Strength"].values[0]
        else:
            strength_B = 0
        
        diff = row["Advanced_Map_Strength"] - strength_B
        score = diff * 0.7 + (df_team_points.loc[df_team_points["Team"] == row["Team"], "Points_Rating_Adjusted"].values[0]
                              - df_team_points.loc[df_team_points["Team"] == opp, "Points_Rating_Adjusted"].values[0]) * 0.3
        prob = 1 / (1 + np.exp(-2*score))
        prob_dict[(row["Team"], opp, row["Map"])] = prob

debug_rows = []
for _, row in map_stats.iterrows():
    team = row["Team"]
    map_ = row["Map"]
    strength_A = row["Advanced_Map_Strength"]
    pr_A = df_team_points.loc[df_team_points["Team"] == team, "Points_Rating_Adjusted"].values[0]
    for opp in all_teams:
        if opp == team:
            continue
        
        opp_match = map_stats[(map_stats["Team"] == opp) & (map_stats["Map"] == map_)]
        if not opp_match.empty:
            strength_B = opp_match["Advanced_Map_Strength"].values[0]
        else:
            strength_B = 0

        pr_B = df_team_points.loc[df_team_points["Team"] == opp, "Points_Rating_Adjusted"].values[0]
        diff = strength_A - strength_B
        pr_diff = pr_A - pr_B
        score = diff * 0.7 + pr_diff * 0.3
        prob = 1 / (1 + np.exp(-2*score))
        
        debug_rows.append({
            "Team_A": team,
            "Team_B": opp,
            "Map": map_,
            "A_AdvMapStrength": strength_A,
            "B_AdvMapStrength": strength_B,
            "A_Points_Rating": pr_A,
            "B_Points_Rating": pr_B,
            "Strength_Diff": diff,
            "Points_Diff": pr_diff,
            "Score": score,
            "Prob_A_Win": prob
        })

df_debug_probs = pd.DataFrame(debug_rows)
df_debug_probs.to_excel("debug_probability_components.xlsx", index=False)

# === СИМУЛЯЦІЯ МОНТЕ-КАРЛО ===
def simulate_monte_carlo(row, num_simulations=10000):
    team_A = clean_val(row["Team_A"])
    team_B = clean_val(row["Team_B"])
    
    # Визначаємо формат на основі кількості колонок з картами
    if "Decider" in row and pd.notna(row["Decider"]):
        # Перевіряємо, чи є колонки для Pick-Ban
        if "Pick_A" in row and pd.notna(row.get("Pick_A")):
            # BO3 або BO5
            if "Map3" in row and pd.notna(row.get("Map3")):
                target_wins = 3
                maps = [clean_val(row.get(f"Map{i}", "Unknown")) for i in range(1, 6)]
            else:
                target_wins = 2
                maps = [clean_val(row["Pick_A"]), clean_val(row["Pick_B"]), clean_val(row["Decider"])]
        else:
            # BO1
            target_wins = 1
            maps = [clean_val(row["Decider"])]
    else:
        return pd.Series(["Unknown", "0:0", "0.0%"], index=["Winner", "Final_Score", "Series_Winrate_%"])
    
    probs_A = [prob_dict.get((team_A, team_B, m), 0.5) for m in maps]

    wins_A_counter = 0
    score_counts = {}
    for _ in range(num_simulations):
        sim_wins_A, sim_wins_B = 0, 0
        for p_A in probs_A:
            if np.random.rand() < p_A:
                sim_wins_A += 1
            else:
                sim_wins_B += 1
            if sim_wins_A == target_wins or sim_wins_B == target_wins:
                break
        final_score = f"{sim_wins_A}:{sim_wins_B}"
        score_counts[final_score] = score_counts.get(final_score, 0) + 1
        if sim_wins_A == target_wins:
            wins_A_counter += 1
    winrate_A = wins_A_counter / num_simulations
    most_likely_score = max(score_counts, key=score_counts.get)
    if winrate_A > 0.5:
        winner = team_A
        series_winrate = winrate_A * 100
        display_score = most_likely_score
    else:
        winner = team_B
        series_winrate = (1 - winrate_A) * 100
        parts = most_likely_score.split(":")
        display_score = f"{parts[1]}:{parts[0]}"
    return pd.Series([winner, display_score, f"{series_winrate:.1f}%"], index=["Winner", "Final_Score", "Series_Winrate_%"])

def export_live_results_template():
    """
    Експортує шаблон Live_Results для заповнення під час турніру
    Містить ВСІ можл��ві комбінації команд на ВСІХ можливих мапах
    """
    live_results_data = []
    
    for team_A, team_B in itertools.combinations(all_teams, 2):
        for map_name in MAP_POOL:
            prob_a = prob_dict.get((team_A, team_B, map_name), 0.5)
            
            live_results_data.append({
                "Team_A": team_A,
                "Team_B": team_B,
                "Map": map_name,
                "Predicted_Result_A": round(prob_a * 100, 2),
                "Predicted_Result_B": round((1 - prob_a) * 100, 2),
                "Actual_Result": ""
            })
    
    df_live_results_template = pd.DataFrame(live_results_data)
    df_live_results_template.to_excel("Live_Results_Cycle_1.xlsx", index=False)
    print(f"✓ Шаблон Live_Results експортовано: Live_Results_Cycle_1.xlsx")
    print(f"  Всього матчів (всі комбо): {len(df_live_results_template)}")
    return df_live_results_template

export_live_results_template()

def process_and_export():
    out_bo1 = df_veto_bo1.copy()
    out_bo3 = df_veto_bo3.copy()
    out_bo5 = df_veto_bo5.copy()
    
    if not out_bo1.empty:
        results = out_bo1.apply(
            lambda r: simulate_monte_carlo(r, 100000), axis=1)
        out_bo1[["Winner", "Final_Score", "Series_Winrate_%"]] = results
        out_bo1["Predicted_Result_A"] = out_bo1["Series_Winrate_%"].str.rstrip('%').astype(float)
        out_bo1["Predicted_Result_B"] = 100 - out_bo1["Predicted_Result_A"]
        out_bo1 = out_bo1.drop(columns=["Series_Winrate_%"], errors="ignore")
    
    if not out_bo3.empty:
        results = out_bo3.apply(
            lambda r: simulate_monte_carlo(r, 100000), axis=1)
        out_bo3[["Winner", "Final_Score", "Series_Winrate_%"]] = results
        out_bo3["Predicted_Result_A"] = out_bo3["Series_Winrate_%"].str.rstrip('%').astype(float)
        out_bo3["Predicted_Result_B"] = 100 - out_bo3["Predicted_Result_A"]
        out_bo3 = out_bo3.drop(columns=["Series_Winrate_%"], errors="ignore")
    
    if not out_bo5.empty:
        results = out_bo5.apply(
            lambda r: simulate_monte_carlo(r, 100000), axis=1)
        out_bo5[["Winner", "Final_Score", "Series_Winrate_%"]] = results
        out_bo5["Predicted_Result_A"] = out_bo5["Series_Winrate_%"].str.rstrip('%').astype(float)
        out_bo5["Predicted_Result_B"] = 100 - out_bo5["Predicted_Result_A"]
        out_bo5 = out_bo5.drop(columns=["Series_Winrate_%"], errors="ignore")
    
    with pd.ExcelWriter("IEM_Cologne_Predicted_Cycle_0.xlsx", engine="openpyxl") as writer:
        out_bo1.to_excel(writer, sheet_name="Best of 1", index=False)
        out_bo3.to_excel(writer, sheet_name="Best of 3", index=False)
        out_bo5.to_excel(writer, sheet_name="Best of 5", index=False)
    
    print("✓ Готово! Дані записані у IEM_Cologne_Predicted_Cycle_0.xlsx")

process_and_export()
