from core.version_manager import create_dataset_version

if __name__ == "__main__":
    config = {
        "lowercase": True,
        "remove_numbers": True,
        "remove_short_words": False,
        "deduplicate": False
    }

    version_id = create_dataset_version(config)
    print("Version ID:", version_id)
