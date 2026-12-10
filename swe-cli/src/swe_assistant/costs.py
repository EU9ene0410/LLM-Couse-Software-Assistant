"""Prices are explicit configuration, never inferred through an exchange rate."""


def estimate_cny(config, input_tokens, output_tokens, cached_tokens=None):
    if input_tokens is None or output_tokens is None or config.input_cny_per_million is None or config.output_cny_per_million is None:
        return None
    cached = 0 if cached_tokens is None or config.cached_input_cny_per_million is None else min(cached_tokens, input_tokens)
    return ((input_tokens - cached) * config.input_cny_per_million
            + cached * (config.cached_input_cny_per_million or 0)
            + output_tokens * config.output_cny_per_million) / 1_000_000
