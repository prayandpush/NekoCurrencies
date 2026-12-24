"""Parsing user text into a conversion query.

The only place that decides what the user wrote: a number, an expression,
words, a currency and the processing mode.
"""

import re
from dataclasses import dataclass

from word2number import w2n

import catalog
import settings
from catalog import INPUT_SYMBOL_CLASS
from math_parser import MathParser


@dataclass(frozen=True)
class Query:
    """Amount and currency extracted from the message."""

    amount: float
    currency: str


_PARSER = MathParser()

# (pattern, group order): what counts as the number and what as the currency.
_AMOUNT_PATTERNS = (
    # Match the entire word so "зл" won't match the start of "злых".
    (r'(\d+(?:[.,]\d+)?)\s*([^\W\d_]+)\b', 'num_first'),
    # "$5", "€10.5"
    (rf'({INPUT_SYMBOL_CLASS})\s*(\d+(?:[.,]\d+)?)', 'sym_first'),
    # "5$", "10.5€"
    (rf'(\d+(?:[.,]\d+)?)\s*({INPUT_SYMBOL_CLASS})', 'num_first'),
    # "USD 5"
    (r'\b([a-z]{3})\s+(\d+(?:[.,]\d+)?)', 'code_first'),
)

_RU_NUMBERS = {
    'ноль': 0, 'один': 1, 'два': 2, 'три': 3, 'четыре': 4, 'пять': 5,
    'шесть': 6, 'семь': 7, 'восемь': 8, 'девять': 9, 'десять': 10,
    'одиннадцать': 11, 'двенадцать': 12, 'тринадцать': 13, 'четырнадцать': 14,
    'пятнадцать': 15, 'шестнадцать': 16, 'семнадцать': 17, 'восемнадцать': 18,
    'девятнадцать': 19, 'двадцать': 20, 'тридцать': 30, 'сорок': 40,
    'пятьдесят': 50, 'шестьдесят': 60, 'семьдесят': 70, 'восемьдесят': 80,
    'девяносто': 90, 'сто': 100, 'двести': 200, 'триста': 300,
    'четыреста': 400, 'пятьсот': 500, 'шестьсот': 600, 'семьсот': 700,
    'восемьсот': 800, 'девятьсот': 900, 'тысяча': 1000, 'тысячи': 1000,
    'тысяч': 1000, 'миллион': 1_000_000, 'миллиона': 1_000_000,
    'миллионов': 1_000_000,
}


def parse(text: str | None, mode: str = settings.DEFAULT_MODE) -> Query | None:
    """Parse the message; None if it has no currency or amount."""
    text = (text or '').strip()
    if not text:
        return None
    if mode not in settings.PROCESSING_MODES:
        mode = settings.DEFAULT_MODE
    lowered = text.lower()

    # Simplified mode reacts only to a number at the start of the message.
    if mode == 'simplified' and not lowered[0].isdigit():
        return None

    return (
        _parse_math(lowered)
        or _parse_amount(lowered)
        or (_parse_words(lowered) if mode == 'advanced' else None)
    )


def normalize_number(text: str) -> str:
    """'1,5' → '1.5', '1 000 000' → '1000000'."""
    text = re.sub(r'(\d+),(\d+)', r'\1.\2', text)
    while re.search(r'\d\s+\d', text):
        text = re.sub(r'(\d)\s+(\d)', r'\1\2', text)
    return text


def _parse_math(text: str) -> Query | None:
    result = _PARSER.evaluate(text)
    if not result:
        return None
    value, currency_text = result
    currency = catalog.resolve(currency_text) if currency_text else None
    currency = currency or catalog.resolve_in_text(text)
    return Query(value, currency) if currency else None


def _parse_amount(text: str) -> Query | None:
    text = normalize_number(text)

    multiplier = 1
    if re.search(r'\d\s*[kк]{2}', text):
        multiplier = 1_000_000
        text = re.sub(r'(\d)\s*[kк]{2}', r'\1', text)
    elif re.search(r'\d\s*[kк](?![^\W\d_])', text):
        multiplier = 1_000
        text = re.sub(r'(\d)\s*[kк](?![^\W\d_])', r'\1', text)

    for pattern, order in _AMOUNT_PATTERNS:
        # Skip unrelated numbers, e.g. "2 tickets for 100 zł".
        for match in re.finditer(pattern, text):
            number, currency_text = match.groups()
            if order in ('sym_first', 'code_first'):
                currency_text, number = number, currency_text
            currency = catalog.resolve(currency_text)
            if currency:
                return Query(float(number) * multiplier, currency)
    return None


def _parse_words(text: str) -> Query | None:
    amount = words_to_number(text)
    if not amount:
        return None
    currency = catalog.resolve_in_text(text)
    return Query(amount, currency) if currency else None


def words_to_number(text: str) -> float | None:
    """'двадцать пять' → 25. w2n first, then the built-in dictionary."""
    clean_text = re.sub(r'[^\w\s]', '', text.lower())
    try:
        return w2n.word_to_num(clean_text)
    except (ValueError, TypeError, AttributeError):
        return _russian_words_to_number(clean_text)


def _russian_words_to_number(text: str) -> float | None:
    total = 0
    current = 0
    for word in text.split():
        number = _RU_NUMBERS.get(word)
        if number is None:
            continue
        if number >= 1000:
            total += (current or 1) * number
            current = 0
        elif number >= 100:
            current = (current or 1) * number
        else:
            current += number
    total += current
    return total if total > 0 else None
