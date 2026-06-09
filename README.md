# anki — 英単語カード自動生成ツール

英単語のリストを渡すと、Claude API で **意味(日本語)・発音記号・例文・和訳・類義語**
を生成し、Anki にインポートできる `.apkg` デッキを自動で作成します。

- 学習対象: **英単語 → 日本語**
- 取り込み方法: **`.apkg` ファイル生成**(genanki)— Anki を起動していなくても作れます
- 生成方法: **Claude API**(構造化出力で安定したカードデータを取得)

## 必要なもの

- Python 3.10 以上
- Anthropic API キー（[console.anthropic.com](https://console.anthropic.com) で取得）

## セットアップ

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
```

## 使い方

1. `words.txt` に覚えたい英単語を1行ずつ書きます（`#` 始まりの行と空行は無視されます）。

   ```text
   abandon
   benefit
   crucial
   ```

2. 生成を実行します。

   ```bash
   python generate_cards.py words.txt -o english.apkg
   ```

3. できあがった `english.apkg` を Anki で開く（またはダブルクリック）するとインポートされます。

### オプション

| オプション | 説明 | 既定値 |
|---|---|---|
| `input`（位置引数） | 単語リストのファイル | `words.txt` |
| `-o, --output` | 出力する `.apkg` ファイル名 | `english.apkg` |
| `-n, --deck-name` | Anki に表示されるデッキ名 | `英単語` |
| `--model` | 使用する Claude モデル | `claude-opus-4-8` |
| `--batch-size` | 1回の API 呼び出しで処理する単語数 | `10` |

例:

```bash
# 自分の単語帳から、デッキ名「TOEIC頻出」で生成
python generate_cards.py my_words.txt -o toeic.apkg -n "TOEIC頻出"
```

### モデルとコストについて

既定では最も高性能な `claude-opus-4-8` を使います。大量の単語を処理してコストを
抑えたい場合は、より安価なモデルに切り替えられます。

```bash
# 環境変数で指定
export ANKI_MODEL=claude-haiku-4-5
python generate_cards.py words.txt

# または引数で指定
python generate_cards.py words.txt --model claude-haiku-4-5
```

## カードの内容

各カードは「英単語 → 日本語」の形式で、表裏は次のようになります。

- **表(問題):** 英単語＋発音記号(IPA)
- **裏(答え):** 品詞・日本語の意味・英語の例文・例文の和訳・類義語

## カスタマイズのヒント

- カードのフィールドや見た目を変えたい場合は `generate_cards.py` の
  `CARD_MODEL`（テンプレートと CSS）を編集してください。
- 生成する情報を増やしたい場合（語源・反意語など）は、`Card` クラスに
  フィールドを追加し、テンプレートと `build_deck` の `fields` を合わせて更新します。
