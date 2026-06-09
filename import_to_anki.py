#!/usr/bin/env python3
"""単語リストからカードを生成し、AnkiConnect で Anki に自動インポートするツール。

ファイルに書き出すのではなく、起動中の Anki に直接カードを追加します。
単語ファイルを渡して1回だけ取り込む通常モードと、ファイルの変更を監視して
追記された単語を自動で取り込み続ける --watch モードがあります。

前提:
- このスクリプトは Anki(デスクトップ版)が動いている PC 上で実行すること。
- Anki に AnkiConnect アドオン(コード: 2055492159)を入れて Anki を起動しておくこと。
  https://ankiweb.net/shared/info/2055492159

使い方:
    export ANTHROPIC_API_KEY=sk-ant-...
    python import_to_anki.py words.txt                 # 1回取り込み
    python import_to_anki.py words.txt --watch         # 監視して自動取り込み
    python import_to_anki.py words.txt -d "英単語::配信"  # デッキ指定

詳細は README.md / CLAUDE.md を参照してください。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import List, Set

import anthropic

import generate_cards as gc


ANKICONNECT_URL = os.environ.get("ANKICONNECT_URL", "http://127.0.0.1:8765")


# --- AnkiConnect 通信 ---------------------------------------------------

class AnkiConnectError(RuntimeError):
    pass


def _invoke(action: str, **params):
    """AnkiConnect の1アクションを呼び出して result を返す。"""
    payload = json.dumps(
        {"action": action, "version": 6, "params": params}
    ).encode("utf-8")
    req = urllib.request.Request(
        ANKICONNECT_URL, data=payload, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as e:
        raise AnkiConnectError(
            "AnkiConnect に接続できませんでした。Anki を起動し、AnkiConnect "
            f"アドオンが有効か確認してください ({ANKICONNECT_URL})。\n詳細: {e}"
        ) from e
    if data.get("error") is not None:
        raise AnkiConnectError(f"AnkiConnect エラー: {data['error']}")
    return data.get("result")


def ensure_model() -> None:
    """ノート種別(カードの雛形)が無ければ作成する。"""
    if gc.MODEL_NAME in _invoke("modelNames"):
        return
    _invoke(
        "createModel",
        modelName=gc.MODEL_NAME,
        inOrderFields=gc.FIELD_NAMES,
        css=gc.CARD_CSS,
        cardTemplates=[
            {"Name": "英→日", "Front": gc.CARD_QFMT, "Back": gc.CARD_AFMT}
        ],
    )
    print(f"ノート種別『{gc.MODEL_NAME}』を作成しました。", file=sys.stderr)


def ensure_deck(deck_name: str) -> None:
    """デッキが無ければ作成する(createDeck は冪等)。"""
    _invoke("createDeck", deck=deck_name)


def add_cards(deck_name: str, cards: List[gc.Card]) -> int:
    """カードを Anki に追加し、追加できた枚数を返す。

    重複(同じ単語が既にデッキにある)カードは自動でスキップされる。
    """
    notes = [
        {
            "deckName": deck_name,
            "modelName": gc.MODEL_NAME,
            "fields": {
                "Word": c.word,
                "IPA": c.ipa,
                "CoreImage": c.core_image,
                "Meaning": c.meaning,
                "ExampleEn": c.example_en,
                "ExampleJa": c.example_ja,
            },
            "tags": ["auto-import"],
            "options": {
                "allowDuplicate": False,
                "duplicateScope": "deck",
            },
        }
        for c in cards
    ]
    # addNotes は追加できなかったノートを None で返す(重複など)。
    results = _invoke("addNotes", notes=notes)
    added = sum(1 for r in results if r is not None)
    skipped = len(results) - added
    if skipped:
        print(f"  ({skipped} 枚は重複のためスキップ)", file=sys.stderr)
    return added


# --- 生成 + 取り込み ----------------------------------------------------

def generate_and_import(
    client: anthropic.Anthropic,
    model: str,
    deck_name: str,
    words: List[str],
    batch_size: int,
) -> int:
    cards = gc.generate_all(client, model, words, batch_size)
    return add_cards(deck_name, cards)


# --- 監視モード ---------------------------------------------------------

def watch_loop(
    client: anthropic.Anthropic,
    model: str,
    deck_name: str,
    path: str,
    batch_size: int,
    interval: float,
) -> None:
    """ファイルを監視し、新しく追記された単語を自動で取り込み続ける。"""
    processed: Set[str] = set()
    # 起動時点の単語をまず取り込む。
    print(
        f"監視を開始します: {path} (Ctrl-C で終了)。新しい行を追記すると自動取り込みします。",
        file=sys.stderr,
    )
    last_mtime = 0.0
    try:
        while True:
            try:
                mtime = os.path.getmtime(path)
            except FileNotFoundError:
                time.sleep(interval)
                continue
            if mtime != last_mtime:
                last_mtime = mtime
                words = gc.read_words(path)
                new_words = [w for w in words if w.lower() not in processed]
                if new_words:
                    print(
                        f"{len(new_words)} 語の新規単語を検出。取り込みます...",
                        file=sys.stderr,
                    )
                    added = generate_and_import(
                        client, model, deck_name, new_words, batch_size
                    )
                    for w in new_words:
                        processed.add(w.lower())
                    print(f"  → {added} 枚を Anki に追加しました。", file=sys.stderr)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n監視を終了しました。", file=sys.stderr)


# --- エントリポイント ---------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="単語リストからカードを生成し、AnkiConnect で Anki に自動インポートします。"
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="words.txt",
        help="英単語/フレーズを1行ずつ書いたテキストファイル (既定: words.txt)",
    )
    parser.add_argument(
        "-d",
        "--deck-name",
        default="英単語",
        help="取り込み先デッキ名。'::' で階層指定可 (既定: 英単語)",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="ファイルを監視し、追記された単語を自動で取り込み続ける",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=3.0,
        help="--watch のポーリング間隔(秒) (既定: 3)",
    )
    parser.add_argument(
        "--model",
        default=gc.DEFAULT_MODEL,
        help=f"使用する Claude モデル (既定: {gc.DEFAULT_MODEL})",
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

    client = anthropic.Anthropic()

    # 接続確認 & 雛形/デッキ準備。
    try:
        _invoke("version")
        ensure_model()
        ensure_deck(args.deck_name)
    except AnkiConnectError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    if args.watch:
        watch_loop(
            client, args.model, args.deck_name, args.input,
            args.batch_size, args.interval,
        )
        return 0

    # 通常モード: 1回だけ取り込む。
    try:
        words = gc.read_words(args.input)
    except FileNotFoundError:
        print(f"エラー: 入力ファイルが見つかりません: {args.input}", file=sys.stderr)
        return 1
    if not words:
        print("エラー: 単語が1つも読み込めませんでした。", file=sys.stderr)
        return 1

    print(
        f"{len(words)} 語を読み込みました。モデル: {args.model} / デッキ: {args.deck_name}",
        file=sys.stderr,
    )
    try:
        added = generate_and_import(
            client, args.model, args.deck_name, words, args.batch_size
        )
    except AnkiConnectError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    print(f"完了: {added} 枚を Anki デッキ『{args.deck_name}』に追加しました。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
