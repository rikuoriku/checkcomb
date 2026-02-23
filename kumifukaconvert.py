import csv

# --- 設定項目 ---
INPUT_FILE = "rules.csv"
OUTPUT_FILE = "pict_rules.txt"
UNSELECTED_VAL = "NA"

def parse_condition(item, val):
    """1マス分のデータをPICTの条件式（文字列）に変換する"""
    if not item or not val:
        return None
    item = item.strip()
    val = val.strip()
    if not item or not val:
        return None

    val = val.replace(">*", UNSELECTED_VAL)

    # --- ご指定の変換ルール ---
    if "*" in val:
        return f'[{item}] LIKE "{val}"'
    else:
        return f'[{item}] = "{val}"'

def invert_condition(cond):
    """最後の条件を反転させてTHEN側に配置する"""
    if " = " in cond:
        return cond.replace(" = ", " <> ")
    elif " <> " in cond:
        return cond.replace(" <> ", " = ")
    elif " LIKE " in cond:
        return f"NOT ({cond})"
    else:
        return f"NOT ({cond})"

# --- 実行部分 ---
if __name__ == "__main__":
    pict_rules = []
    
    try:
        with open(INPUT_FILE, "r", encoding="shift_jis", errors="replace") as f:
            reader = csv.reader(f)
            for row in reader:
                # ヘッダー行をスキップ
                if row and len(row) > 0 and "項目" in str(row[0]):
                    continue
                    
                conditions = []
                for i in range(0, min(len(row), 12), 2):
                    if i + 1 < len(row): 
                        cond = parse_condition(row[i], row[i+1])
                        if cond:
                            conditions.append(cond)
                
                # PICTが絶対に誤認しない「IF...THEN...」構文に組み立てる
                if len(conditions) >= 2:
                    if_part = " AND ".join(conditions[:-1])
                    then_part = invert_condition(conditions[-1])
                    pict_rules.append(f"IF {if_part} THEN {then_part};")
                elif len(conditions) == 1:
                    pict_rules.append(f"{invert_condition(conditions[0])};")

        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            for rule in pict_rules:
                f.write(rule + "\n")
                
        print(f"成功: {len(pict_rules)} 件のルールを {OUTPUT_FILE} に出力しました。")

    except FileNotFoundError:
        print(f"エラー: {INPUT_FILE} が見つかりません。")
    except Exception as e:
        print(f"予期せぬエラーが発生しました: {e}")