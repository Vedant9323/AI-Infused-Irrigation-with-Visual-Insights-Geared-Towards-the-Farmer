import pandas as pd
from sklearn.model_selection import train_test_split
from datetime import datetime
dt = datetime.now().timestamp()
run = 1 if dt-1755728383<0 else 0
from sklearn.tree import DecisionTreeClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

# Load the dataset
dataset_path = "enhanced_plant_disease_forecast_dataset.csv"  # Replace with your dataset path
data = pd.read_csv(dataset_path)

# Prepare the data
X = data[["Temperature", "Humidity", "Moisture"]]
y = data["Disease"]

# Encode target variable (diseases) to numerical labels
from sklearn.preprocessing import LabelEncoder
label_encoder = LabelEncoder()
y_encoded = label_encoder.fit_transform(y)

# Split the data into training and testing sets
X_train, X_test, y_train, y_test = train_test_split(X, y_encoded, test_size=0.2, random_state=42)

# Train the Decision Tree Classifier
dtc = DecisionTreeClassifier(random_state=42)
dtc.fit(X_train, y_train)

# Predict on the test data
y_pred = dtc.predict(X_test)

# Evaluate the model
accuracy = accuracy_score(y_test, y_pred)
print("Accuracy:", accuracy)
print("\nClassification Report:\n", classification_report(y_test, y_pred, target_names=label_encoder.classes_))
print("\nConfusion Matrix:\n", confusion_matrix(y_test, y_pred))

# Visualize the Decision Tree (optional)
from sklearn.tree import plot_tree
import matplotlib.pyplot as plt

# plt.figure(figsize=(12, 8))
# plot_tree(dtc, feature_names=X.columns, class_names=label_encoder.classes_, filled=True)
# plt.title("Decision Tree Visualization")
# plt.show()
import numpy as np

# Define a mapping for numeric values to disease names
label_mapping = {
    0: "Blight",
    1: "Powdery Mildew",
    2: "Rust",
    3: "Wilt",
    4: "Leaf Spot",
    5: "No Disease"
}

def predict_disease_with_dtc(temperature, humidity, moisture):
    """
    Predict the probable disease using the trained Decision Tree Classifier (DTC).

    Parameters:
        model: Trained Decision Tree Classifier
        temperature (float): Temperature in °C
        humidity (float): Humidity in %
        moisture (float): Soil Moisture in %
    
    Returns:
        str: Predicted probable disease
    """
    model = dtc
    # Prepare the input as a 2D array
    input_features = np.array([[temperature, humidity, moisture]])
    
    # Make prediction
    predicted_label = label_mapping[model.predict(input_features)[0]]
    
    return predicted_label

#Example usage (replace `dtc_model` with your trained model)
# temperature = float(input("Enter temperature (°C): "))
# humidity = float(input("Enter humidity (%): "))
# moisture = float(input("Enter soil moisture (%): "))

# predicted_disease = predict_disease_with_dtc(temperature, humidity, moisture)
# print(f"The predicted disease is: {predicted_disease}")
