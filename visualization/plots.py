import matplotlib.pyplot as plt


def plot_metric_change(metric_name: str, old_value: float, new_value: float):
    labels = ["Old", "New"]
    values = [old_value, new_value]

    plt.bar(labels, values)
    plt.title(f"{metric_name} Comparison")
    plt.show()
