#!/usr/bin/env python3
"""英単語・フレーズのリストから Anki 取り込み用カードを自動生成するツール。

英単語・フレーズ・短い文を1行ずつ書いたテキストファイルを渡すと、
Claude API で 発音(IPA)・コアイメージ・意味・例文・和訳 を生成し、
タブ区切り(TSV)または Anki の .apkg として書き出します。

TSV のフィールド順:
    単語 [TAB] 発音 [TAB] コアイメージ [TAB] 意味 [TAB] 例文 [TAB] 和訳

使い方:
    export ANTHROPIC_API_KEY=sk-ant-...
    python generate_cards.py words.txt              # cards.tsv を生成
    python generate_cards.py words.txt -o - | pbcopy  # 標準出力へ
    python generate_cards.py words.txt --format apkg # english.apkg を生成

詳細は README.md / CLAUDE.md を参照してください。
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List

import anthropic
from pydantic import BaseModel, Field


# --- 設定 ---------------------------------------------------------------

# 既定の Claude モデル。ANKI_MODEL 環境変数で上書きできます
# (例: コストを抑えたい場合は claude-haiku-4-5)。
DEFAULT_MODEL = os.environ.get("ANKI_MODEL", "claude-opus-4-8")

# genanki がカードの同一性を判断するための固定 ID。
MODEL_ID = 1607392319
DECK_ID = 2059400110


# --- Claude が返すデータ構造 -------------------------------------------

class Card(BaseModel):
    """1語(またはフレーズ・文)分のカード情報。"""

    word: str = Field(description="見出し。入力された語/フレーズ/文をそのまま")
    ipa: str = Field(description="発音記号。スラッシュ囲みのアメリカ英語 IPA。例: /ɡɛt/")
    core_image: str = Field(description="語の根っこのイメージを日本語1行で")
    meaning: str = Field(description="日本語の意味。複数あれば「/」で区切る")
    example_en: str = Field(
        description="その語の自然でカジュアルな英語例文。実際に口から出そうな日常会話"
    )
    example_ja: str = Field(description="例文の自然な日本語訳(口語)")


class CardBatch(BaseModel):
    """複数カードをまとめて受け取るためのラッパ。"""

    cards: List[Card]


# 学習者の文脈をプロンプトに織り込み、例文・コアイメージをその世界観に寄せる。
SYSTEM_PROMPT = """\
あなたは英語学習者向けの単語カードを作る専門家です。
与えられた英単語・フレーズ・短い文それぞれについて、日本人大学生の学習者向けに
カードを作成します。

学習者の文脈:
- 日本人大学生。英語イマージョン中で、SpongeBob と IShowSpeed をメインに視聴している。
- 単語を「コアイメージ(語の根っこの感覚)」で捉えるスタイルで学んでいる。
- IELTS 6.0 → 7.0 が目標。
- カナダ(カルガリー)からマレーシア(KL)へ移住予定。

各フィールドの作り方:
- 発音: スラッシュで囲んだアメリカ英語の IPA 表記(例: /ɡɛt/)。
- コアイメージ: その語の根っこのイメージを日本語1行で。和訳の寄せ集めではなく、
  なぜ複数の意味につながるのかが腑に落ちる「感覚」を書く。
- 意味: 日本語。複数あれば「/」で区切る。
- 例文: SpongeBob や IShowSpeed のような、実際に口から出そうなカジュアルで自然な英文。
  教科書的な堅い文は避ける。大学・配信視聴・移住などの場面が自然なら活用してよい。
- 和訳: 例文の自然な口語の日本語訳。

入力された語と同じ綴り・同じ順序で返してください。
"""


# --- 入力の読み込み -----------------------------------------------------

def read_words(path: str) -> List[str]:
    """単語/フレーズのリストを読み込む。空行と '#' で始まる行は無視。"""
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
                    "次の英単語・フレーズそれぞれについて単語カードを作成してください。\n\n"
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


# --- TSV 出力 -----------------------------------------------------------

def _clean(text: str) -> str:
    """TSV のフィールドを壊さないようタブ・改行を空白に潰す。"""
    return " ".join(text.replace("\t", " ").split())


def cards_to_tsv(cards: List[Card]) -> str:
    """カード一覧をタブ区切りテキストに変換する。

    フィールド順: 単語 / 発音 / コアイメージ / 意味 / 例文 / 和訳
    """
    lines = []
    for c in cards:
        lines.append(
            "\t".join(
                _clean(x)
                for x in (
                    c.word,
                    c.ipa,
                    c.core_image,
                    c.meaning,
                    c.example_en,
                    c.example_ja,
                )
            )
        )
    return "\n".join(lines) + "\n"


# --- .apkg 出力 ---------------------------------------------------------

def _build_card_model():
    import genanki

    return genanki.Model(
        MODEL_ID,
        "英単語 (コアイメージ式)",
        fields=[
            {"name": "Word"},
            {"name": "IPA"},
            {"name": "CoreImage"},
            {"name": "Meaning"},
            {"name": "ExampleEn"},
            {"name": "ExampleJa"},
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
<div class="core">コアイメージ: {{CoreImage}}</div>
<div class="meaning">{{Meaning}}</div>
<div class="example">{{ExampleEn}}</div>
<div class="example-ja">{{ExampleJa}}</div>
""",
            }
        ],
        css="""
.card {
  font-family: -apple-system, "Hiragino Sans", sans-serif;
  font-size: 20px; text-align: center; color: #1a1a1a; background-color: #fafafa;
}
.word { font-size: 34px; font-weight: bold; margin-bottom: 6px; }
.ipa { color: #888; font-size: 18px; }
.core { color: #c0392b; font-size: 17px; margin-top: 10px; }
.meaning { font-size: 24px; font-weight: bold; margin: 8px 0; }
.example { margin-top: 14px; }
.example-ja { color: #555; font-size: 18px; }
hr#answer { margin: 16px 0; }
""",
    )


def write_apkg(deck_name: str, cards: List[Card], output: str) -> None:
    import genanki

    model = _build_card_model()
    deck = genanki.Deck(DECK_ID, deck_name)
    for c in cards:
        deck.add_note(
            genanki.Note(
                model=model,
                fields=[
                    c.word, c.ipa, c.core_image, c.meaning, c.example_en, c.example_ja
                ],
            )
        )
    genanki.Package(deck).write_to_file(output)


# --- エントリポイント ---------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="英単語・フレーズのリストから Anki 取り込み用カードを生成します。"
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="words.txt",
        help="英単語/フレーズを1行ずつ書いたテキストファイル (既定: words.txt)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="出力先。'-' で標準出力 (既定: tsv は cards.tsv / apkg は english.apkg)",
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=["tsv", "apkg"],
        default="tsv",
        help="出力形式 (既定: tsv)。Anki は TSV を直接取り込めます",
    )
    parser.add_argument(
        "-n",
        "--deck-name",
        default="英単語",
        help="apkg のときのデッキ名 (既定: 英単語)",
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
        print("エラー: 環境変数 ANTHROPIC_API_KEY が設定されていません。", file=sys.stderr)
        return 1

    try:
        words = read_words(args.input)
    except FileNotFoundError:
        print(f"エラー: 入力ファイルが見つかりません: {args.input}", file=sys.stderr)
        return 1

    if not words:
        print("エラー: 単語が1つも読み込めませんでした。", file=sys.stderr)
        return 1

    print(f"{len(words)} 語を読み込みました。モデル: {args.model}", file=sys.stderr)

    client = anthropic.Anthropic()
    cards = generate_all(client, args.model, words, args.batch_size)

    if args.format == "tsv":
        tsv = cards_to_tsv(cards)
        if args.output in (None, "cards.tsv"):
            output = "cards.tsv"
            with open(output, "w", encoding="utf-8") as f:
                f.write(tsv)
            print(f"完了: {len(cards)} 行を {output} に書き出しました。", file=sys.stderr)
            print(
                "Anki の「ファイル > 読み込み」でこの TSV を取り込めます"
                "(フィールド区切り=タブ)。",
                file=sys.stderr,
            )
        elif args.output == "-":
            sys.stdout.write(tsv)
        else:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(tsv)
            print(f"完了: {len(cards)} 行を {args.output} に書き出しました。", file=sys.stderr)
    else:  # apkg
        output = args.output if args.output not in (None, "-") else "english.apkg"
        write_apkg(args.deck_name, cards, output)
        print(f"完了: {len(cards)} 枚のカードを {output} に書き出しました。", file=sys.stderr)
        print("Anki でこのファイルを開くとインポートできます。", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
