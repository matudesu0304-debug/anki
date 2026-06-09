#!/usr/bin/env python3
"""英単語リストから Anki デッキ (.apkg) を自動生成するツール。

英単語を1行ずつ書いたテキストファイルを渡すと、Claude API で
意味(日本語)・発音記号・例文・和訳・類義語を生成し、genanki で
インポート可能な .apkg ファイルを書き出します。

使い方:
    export ANTHROPIC_API_KEY=sk-ant-...
    python generate_cards.py words.txt -o english.apkg

詳細は README.md を参照してください。
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List

import anthropic
import genanki
from pydantic import BaseModel, Field


# --- 設定 ---------------------------------------------------------------

# 既定の Claude モデル。ANKI_MODEL 環境変数で上書きできます
# (例: コストを抑えたい場合は claude-haiku-4-5)。
DEFAULT_MODEL = os.environ.get("ANKI_MODEL", "claude-opus-4-8")

# genanki がカードの同一性を判断するための固定 ID。
# 値を変えると別のノート種別/デッキとして扱われるため固定しておきます。
MODEL_ID = 1607392319
DECK_ID = 2059400110


# --- Claude が返すデータ構造 -------------------------------------------

class Card(BaseModel):
    """1単語分のカード情報。"""

    word: str = Field(description="見出しの英単語(入力された語をそのまま)")
    ipa: str = Field(description="発音記号 (IPA)。例: /əˈbændən/")
    part_of_speech: str = Field(description="品詞を日本語で。例: 動詞, 名詞, 形容詞")
    meaning: str = Field(description="日本語での意味。複数あれば「、」で区切る")
    example_en: str = Field(description="その単語を使った自然な英語の例文")
    example_ja: str = Field(description="例文の自然な日本語訳")
    synonyms: List[str] = Field(description="類義語(英単語)を0〜3個。なければ空配列")


class CardBatch(BaseModel):
    """複数カードをまとめて受け取るためのラッパ。"""

    cards: List[Card]


SYSTEM_PROMPT = (
    "あなたは英語学習者向けの単語カードを作る専門家です。"
    "与えられた英単語それぞれについて、日本人学習者にとって分かりやすいカードを作成します。"
    "意味は簡潔で正確な日本語にし、例文はその単語の典型的な使い方を示す自然な英文にしてください。"
    "発音記号は一般的なアメリカ英語の IPA 表記を用います。"
    "入力された単語と同じ綴り・同じ順序で返してください。"
)


# --- Anki ノート種別の定義 ---------------------------------------------

CARD_MODEL = genanki.Model(
    MODEL_ID,
    "英単語 (自動生成)",
    fields=[
        {"name": "Word"},
        {"name": "IPA"},
        {"name": "PartOfSpeech"},
        {"name": "Meaning"},
        {"name": "ExampleEn"},
        {"name": "ExampleJa"},
        {"name": "Synonyms"},
    ],
    templates=[
        {
            "name": "英→日",
            "qfmt": """
<div class="word">{{Word}}</div>
<div class="ipa">{{IPA}}</div>
""",
            "afmt": """
{{FrontSide}}
<hr id="answer">
<div class="pos">{{PartOfSpeech}}</div>
<div class="meaning">{{Meaning}}</div>
<div class="example">{{ExampleEn}}</div>
<div class="example-ja">{{ExampleJa}}</div>
{{#Synonyms}}<div class="synonyms">類義語: {{Synonyms}}</div>{{/Synonyms}}
""",
        }
    ],
    css="""
.card {
  font-family: -apple-system, "Hiragino Sans", sans-serif;
  font-size: 20px;
  text-align: center;
  color: #1a1a1a;
  background-color: #fafafa;
}
.word { font-size: 34px; font-weight: bold; margin-bottom: 6px; }
.ipa { color: #888; font-size: 18px; }
.pos { color: #c0392b; font-size: 16px; margin-top: 10px; }
.meaning { font-size: 24px; font-weight: bold; margin: 8px 0; }
.example { margin-top: 14px; }
.example-ja { color: #555; font-size: 18px; }
.synonyms { color: #2980b9; font-size: 16px; margin-top: 12px; }
hr#answer { margin: 16px 0; }
""",
)


# --- 入力の読み込み -----------------------------------------------------

def read_words(path: str) -> List[str]:
    """単語リストを読み込む。空行と '#' で始まる行は無視。"""
    words: List[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            word = line.strip()
            if not word or word.startswith("#"):
                continue
            words.append(word)
    # 重複を順序を保ったまま除去
    seen = set()
    unique = []
    for w in words:
        key = w.lower()
        if key not in seen:
            seen.add(key)
            unique.append(w)
    return unique


# --- Claude でカード情報を生成 -----------------------------------------

def generate_batch(
    client: anthropic.Anthropic, model: str, words: List[str]
) -> List[Card]:
    """単語のまとまりを1回の API 呼び出しでカード化する。"""
    word_list = "\n".join(f"- {w}" for w in words)
    response = client.messages.parse(
        model=model,
        max_tokens=8000,
        system=SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": (
                    "次の英単語それぞれについて単語カードを作成してください。\n\n"
                    f"{word_list}"
                ),
            }
        ],
        output_format=CardBatch,
    )
    batch = response.parsed_output
    if batch is None:
        raise RuntimeError(
            "Claude の応答を解析できませんでした。"
            f"stop_reason={response.stop_reason}"
        )
    return batch.cards


def generate_all(
    client: anthropic.Anthropic, model: str, words: List[str], batch_size: int
) -> List[Card]:
    """全単語をバッチ処理してカード一覧を返す。"""
    cards: List[Card] = []
    for i in range(0, len(words), batch_size):
        chunk = words[i : i + batch_size]
        print(
            f"  生成中 {i + 1}-{i + len(chunk)} / {len(words)} ...",
            file=sys.stderr,
        )
        cards.extend(generate_batch(client, model, chunk))
    return cards


# --- デッキの書き出し ---------------------------------------------------

def build_deck(deck_name: str, cards: List[Card]) -> genanki.Deck:
    deck = genanki.Deck(DECK_ID, deck_name)
    for card in cards:
        note = genanki.Note(
            model=CARD_MODEL,
            fields=[
                card.word,
                card.ipa,
                card.part_of_speech,
                card.meaning,
                card.example_en,
                card.example_ja,
                "、".join(card.synonyms),
            ],
        )
        deck.add_note(note)
    return deck


# --- エントリポイント ---------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="英単語リストから Anki デッキ (.apkg) を生成します。"
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="words.txt",
        help="英単語を1行ずつ書いたテキストファイル (既定: words.txt)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="english.apkg",
        help="出力する .apkg ファイル名 (既定: english.apkg)",
    )
    parser.add_argument(
        "-n",
        "--deck-name",
        default="英単語",
        help="Anki 内に表示されるデッキ名 (既定: 英単語)",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"使用する Claude モデル (既定: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="1回の API 呼び出しで処理する単語数 (既定: 10)",
    )
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "エラー: 環境変数 ANTHROPIC_API_KEY が設定されていません。",
            file=sys.stderr,
        )
        return 1

    try:
        words = read_words(args.input)
    except FileNotFoundError:
        print(f"エラー: 入力ファイルが見つかりません: {args.input}", file=sys.stderr)
        return 1

    if not words:
        print("エラー: 単語が1つも読み込めませんでした。", file=sys.stderr)
        return 1

    print(f"{len(words)} 単語を読み込みました。モデル: {args.model}", file=sys.stderr)

    client = anthropic.Anthropic()
    cards = generate_all(client, args.model, words, args.batch_size)

    deck = build_deck(args.deck_name, cards)
    genanki.Package(deck).write_to_file(args.output)

    print(
        f"完了: {len(cards)} 枚のカードを {args.output} に書き出しました。",
        file=sys.stderr,
    )
    print(
        "Anki でこのファイルを開く(またはダブルクリック)するとインポートできます。",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
