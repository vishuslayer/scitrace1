def get_experiment_variants(base_config: dict) -> list[dict]:
    """
    Generate different preprocessing configurations.
    """

    variants = []

    # Variant 1: No cleaning
    config1 = base_config.copy()
    config1["clean_text"] = False
    variants.append(config1)

    # Variant 2: Clean only
    config2 = base_config.copy()
    config2["clean_text"] = True
    config2["remove_duplicates"] = False
    variants.append(config2)

    # Variant 3: Full cleaning
    config3 = base_config.copy()
    config3["clean_text"] = True
    config3["remove_duplicates"] = True
    variants.append(config3)

    return variants
