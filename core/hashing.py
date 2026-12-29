import hashlib
import json

def generate_version_hash(raw_data_bytes, config):
    config_string = json.dumps(config, sort_keys=True)
    combined = raw_data_bytes + config_string.encode()
    return hashlib.sha256(combined).hexdigest()
