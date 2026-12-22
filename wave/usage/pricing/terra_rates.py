"""Scalar gpt-6.1-terra reference costs in 1e-7 USD.

https://developers.openai.com/api/docs/models/gpt-6.1-terra?site_locale=en
Coefficients use doubled units so fractional token prices remain exact.
"""

# Order: input, cached read, output, 30-minute cache write.
_SHORT_RATES = (20, 1, 100, 25)
_LONG_RATES = (40, 2, 150, 50)


def calculate(total, cached, output, written=0, hour=0):
    """Validate Sol-compatible counts and round the complete cost half-up once."""
    for count in (total, cached, output, written, hour):
        if type(count) is not int or not 0 <= count <= 1_000_000_000:
            return None
    if cached + written > total or hour != 0:
        return None
    input_rate, read_rate, output_rate, write_rate = (
        _LONG_RATES if total > 272_000 else _SHORT_RATES)
    doubled = (input_rate * (total - cached - written)
               + read_rate * cached + write_rate * written
               + output_rate * output)
    return (doubled + 1) // 2
