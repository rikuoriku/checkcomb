import csv
INPUT_FILE="items.csv"
OUTPUT_FILE="pict_parameters.txt"
UNSELECTED_VAL="NA"
def generate_parameters():
    item_dict = {}
    success_count = 0

    try:
        # UTF-8で読み込み
        with open(INPUT_FILE, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f)
            
            for row in reader:
                # 空行や列不足をスキップ
                if not row or len(row) < 2:
                    continue
                
                item = row[0].strip()
                val = row[1].strip()
                
                # ヘッダー行をスキップ
                if item == "項目" or item == "":
                    continue
                    
                # 辞書に項目が存在しなければ、リストを初期化
                if item not in item_dict:
                    item_dict[item] = []
                
                # 重複登録を防ぎつつ選択肢を追加
                if val not in item_dict[item]:
                    item_dict[item].append(val)

        # PICT形式でファイルに書き出し
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            for item, vals in item_dict.items():
                # 各項目の先頭に「未選択」を必ず追加する
                all_vals = [UNSELECTED_VAL] + vals
                
                # 「項目名: 未選択, 値1, 値2...」の形式で書き込み
                line = f"{item}: {', '.join(all_vals)}"
                f.write(line + "\n")
                success_count += 1
                
        print(f"成功: {success_count} 項目のパラメータ定義を {OUTPUT_FILE} に出力しました。")

    except FileNotFoundError:
        print(f"エラー: {INPUT_FILE} が見つかりません。")
    except Exception as e:
        print(f"予期せぬエラーが発生しました: {e}")

if __name__ == "__main__":
    generate_parameters()