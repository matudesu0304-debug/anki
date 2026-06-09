# anki — 英単語カード自動生成ツール

英単語・フレーズのリストを渡すと、Claude API で
**発音(IPA)・コアイメージ・意味・例文・和訳** を生成し、
Anki に取り込める **タブ区切り(TSV)** または **`.apkg`** を自動で書き出します。

例文はあなたの学習文脈（SpongeBob / IShowSpeed のカジュアルな話し言葉、
コアイメージ式、IELTS 6.0→7.0、カナダ→マレーシア移住）に寄せて生成されます。
詳しい生成ルールは [`CLAUDE.md`](./CLAUDE.md) を参照してください。

## カードのフィールド

TSV のフィールド順（タブ区切り）:

```
単語 [TAB] 発音 [TAB] コアイメージ [TAB] 意味 [TAB] 例文 [TAB] 和訳
```

| フィールド | 内容 |
|---|---|
| 単語 | 見出し。単語でもフレーズでも文の塊でもOK |
| 発音 | スラッシュ囲みのアメリカ英語 IPA（例: `/ɡɛt/`） |
| コアイメージ | 語の根っこの感覚を日本語1行で |
| 意味 | 日本語。複数は `/` 区切り |
| 例文 | 口から出そうなカジュアルな英文 |
| 和訳 | 例文の口語訳 |

## 必要なもの

- Python 3.10 以上
- Anthropic API キー（[console.anthropic.com](https://console.anthropic.com) で取得）

## セットアップ

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
```

## 使い方

1. `words.txt` に覚えたい英単語・フレーズを1行ずつ書きます（`#` 始まりと空行は無視）。

   ```text
   get
   show up
   no cap
   ```

2. 生成します。

   ```bash
   # TSV を cards.tsv に書き出し（既定）
   python generate_cards.py words.txt

   # 標準出力に出してクリップボードへ
   python generate_cards.py words.txt -o - | pbcopy

   # .apkg として書き出し
   python generate_cards.py words.txt --format apkg -o english.apkg
   ```

3. Anki に取り込みます。
   - **TSV**: Anki の「ファイル > 読み込み」で `cards.tsv` を選び、
     フィールド区切りを **タブ**、フィールドの対応を上記の順に設定。
   - **.apkg**: ファイルを開く（またはダブルクリック）でインポート。

### オプション

| オプション | 説明 | 既定値 |
|---|---|---|
| `input`（位置引数） | 単語/フレーズのファイル | `words.txt` |
| `-o, --output` | 出力先。`-` で標準出力 | tsv:`cards.tsv` / apkg:`english.apkg` |
| `-f, --format` | 出力形式 `tsv` / `apkg` | `tsv` |
| `-n, --deck-name` | apkg のときのデッキ名 | `英単語` |
| `--model` | 使用する Claude モデル | `claude-opus-4-8` |
| `--batch-size` | 1回の API 呼び出しで処理する単語数 | `10` |

## Anki へ自動インポート（AnkiConnect）

ファイルに書き出さず、起動中の Anki に**直接カードを追加**できます。
`import_to_anki.py` が AnkiConnect 経由でカードを送り込みます。

> ⚠️ このスクリプトは **Anki(デスクトップ版)が動いている PC 上で実行**してください。
> リモートのサーバや別の PC からは、あなたのローカル Anki には届きません。

### 準備（初回のみ）

1. Anki デスクトップ版をインストール。
2. アドオン **AnkiConnect**（コード: `2055492159`）を追加して Anki を再起動。
   - Anki の「ツール > アドオン > 新規追加」にコードを貼り付け。
3. 取り込みのたびに **Anki を起動しておく**。

### 使い方

```bash
export ANTHROPIC_API_KEY=sk-ant-...

# words.txt の単語を生成して Anki に1回取り込む
python import_to_anki.py words.txt

# デッキを指定（'::' で階層）
python import_to_anki.py words.txt -d "英単語::配信"

# ファイルを監視し、追記した単語を自動で取り込み続ける
python import_to_anki.py words.txt --watch
```

`--watch` を起動したまま `words.txt` に単語を追記して保存すると、
新しく増えた行だけが自動でカード化され Anki に入ります。
ノート種別とデッキは無ければ自動で作成され、同じ単語の重複は自動でスキップされます。

### モデルとコストについて

既定は最も高性能な `claude-opus-4-8`。大量処理でコストを抑えたいときは、
より安価なモデルに切り替えられます。

```bash
export ANKI_MODEL=claude-haiku-4-5
python generate_cards.py words.txt
# または
python generate_cards.py words.txt --model claude-haiku-4-5
```

## カスタマイズのヒント

- 例文のトーンや学習文脈は `generate_cards.py` の `SYSTEM_PROMPT` で調整できます。
- フィールドを増やしたい場合（語源・反意語など）は `Card` クラスにフィールドを追加し、
  `cards_to_tsv` と `.apkg` 用テンプレートを合わせて更新します。
