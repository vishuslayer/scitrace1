import pandas as pd

input_path = "data/raw/sms_spam.txt"
output_path = "data/raw/sms_spam.csv"

df = pd.read_csv(input_path, sep="\t", header=None, names=["label", "text"])
df.to_csv(output_path, index=False)

print("Converted successfully.")
