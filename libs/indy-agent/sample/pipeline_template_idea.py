from kfp import dsl, compiler, Client
from kfp.dsl import Dataset, Input, Output, Metrics, ClassificationMetrics, Model
from typing import NamedTuple

@dsl.component(base_image='bitnami/pytorch')
def get_mnist_dataset(dataset: Output[Dataset]):
    import ssl
    import torchvision.datasets as datasets
    # Globally disable SSL certificate verification
    ssl._create_default_https_context = ssl._create_unverified_context
    
    train_set = datasets.MNIST(root=dataset.path, train=True, download=True)

    print("MNIST dataset downloaded!")
    print(f"Dataset saved to {dataset.path} path\nand {dataset.uri} uri")

@dsl.component(base_image='bitnami/pytorch',
              packages_to_install=['scikit-learn', 'onnx', 'onnxscript'])
def train_model(dataset: Input[Dataset], scalar_metrics: Output[Metrics], cls_metrics: Output[ClassificationMetrics], mnist_model: Output[Model]):
    import torch
    import torch.nn as nn
    import torch.optim as optim
    import torchvision
    import torchvision.transforms as transforms
    from torch.utils.data import DataLoader
    from sklearn.metrics import confusion_matrix, classification_report
    from pathlib import Path
    import onnx

    # hyperparameters
    batch_size = 64
    learning_rate = 0.001
    epochs = 10
    train_losses = []

    # preprocessing
    transform = transforms.Compose([
        transforms.ToTensor(),
        transforms.Normalize((0.1307,), (0.3081,))
    ])

    train_dataset = torchvision.datasets.MNIST(root=dataset.path, train=True, transform=transform, download=False)
    test_dataset = torchvision.datasets.MNIST(root=dataset.path, train=False, transform=transform, download=False)

    train_loader = DataLoader(train_dataset, batch_size=batch_size, shuffle=True)
    test_loader = DataLoader(test_dataset, batch_size=batch_size, shuffle=False)

    # model
    class SimpleCNN(nn.Module):
        def __init__(self):
            super(SimpleCNN, self).__init__()
            self.conv1 = nn.Conv2d(1, 32, 3, padding=1)
            self.conv2 = nn.Conv2d(32, 64, 3, padding=1)
            self.pool = nn.MaxPool2d(2, 2)
            self.fc1 = nn.Linear(64 * 7 * 7, 128)
            self.fc2 = nn.Linear(128, 10)

        def forward(self, x):
            x = self.pool(torch.relu(self.conv1(x)))
            x = self.pool(torch.relu(self.conv2(x)))
            x = x.view(-1, 64 * 7 * 7)
            x = torch.relu(self.fc1(x))
            x = self.fc2(x)
            return x


    device = torch.device("cpu")
    model = SimpleCNN().to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = optim.Adam(model.parameters(), lr=learning_rate)

    # training loop
    model.train()
    for epoch in range(epochs):
        total_loss = 0
        for images, labels in train_loader:
            images, labels = images.to(device), labels.to(device)

            optimizer.zero_grad()
            pred = model(images)
            loss = criterion(pred, labels)
            loss.backward()
            optimizer.step()

            total_loss += loss.item()

        epoch_loss = total_loss / len(train_loader)
        train_losses.append(epoch_loss)
        print(f"Epoch [{epoch + 1}/{epochs}, Loss: {epoch_loss:.4f}")



    # validation loop
    model.eval()
    y_true = []
    y_pred = []
    with torch.no_grad():
        for images, labels in test_loader:
            images, labels = images.to(device), labels.to(device)
            pred = model(images)
            _, predictions = torch.max(pred, 1)
            y_true.extend(labels)
            y_pred.extend(predictions)

    # prepare metrics
    categories = [str(i) for i in range(10)]
    matrix = confusion_matrix(y_true, y_pred, labels=list(range(10)))
    cls_metrics.log_confusion_matrix(categories=categories, matrix=matrix.tolist())

    report = classification_report(y_true, y_pred, target_names=categories, output_dict=True)

    # log metrics per class
    for digit in categories:
        metrics_dict = report[digit]
        scalar_metrics.log_metric(f"digit_{digit}_precision", float(metrics_dict["precision"]))
        scalar_metrics.log_metric(f"digit_{digit}_recall", float(metrics_dict["recall"]))
        scalar_metrics.log_metric(f"digit_{digit}_f1_score", float(metrics_dict["f1-score"]))
        scalar_metrics.log_metric(f"digit_{digit}_support", float(metrics_dict["support"]))

    # log macro averages
    scalar_metrics.log_metric("macro_avg_precision", float(report["macro avg"]["precision"]))
    scalar_metrics.log_metric("macro_avg_recall", float(report["macro avg"]["recall"]))
    scalar_metrics.log_metric("macro_avg_f1_score", float(report["macro avg"]["f1-score"]))
    scalar_metrics.log_metric("macro_avg_support", float(report["macro avg"]["support"]))

    # log weighted averages
    scalar_metrics.log_metric("weighted_avg_precision", float(report["weighted avg"]["precision"]))
    scalar_metrics.log_metric("weighted_avg_recall", float(report["weighted avg"]["recall"]))
    scalar_metrics.log_metric("weighted_avg_f1_score", float(report["weighted avg"]["f1-score"]))
    scalar_metrics.log_metric("weighted_avg_support", float(report["weighted avg"]["support"]))

    # save model
    mnist_model.framework = "onnx"
    mnist_model.metadata["macro_avg_f1"] = float(report["macro avg"]["f1-score"])

    model_name = "mnist-model"
    export_path = Path(f"{mnist_model.path}/mnist_repo/{model_name}/1/model.onnx")
    export_path.parent.mkdir(parents=True, exist_ok=True)
    example_inputs = (torch.randn(1, 1, 28, 28),)
    batch_dim = torch.export.Dim("batch", min=1, max=1024)
    dynamic_shapes = {"x": {0: batch_dim}}
    
    
    input_names = ["input_image"]
    output_names = ["prediction"]
    onnx_program = torch.onnx.export(model,
                                     example_inputs,
                                     dynamo=True,
                                     opset_version=17,
                                     dynamic_shapes=dynamic_shapes,
                                     input_names=input_names,
                                     output_names=output_names
                                     )

    onnx_program.save(str(export_path))
    
    # force onnx IR v9
    v9 = onnx.load(str(export_path))
    v9.ir_version = 9
    onnx.save(v9, str(export_path))

    # write config.pbtxt for kserve with triton inference server with ORT backend
    config_path = Path(f"{mnist_model.path}/mnist_repo/{model_name}/config.pbtxt")
    config_content = f"""name: "{model_name}"
backend: "onnxruntime"
max_batch_size : 256
input [
  {{
    name: "{input_names[0]}"
    data_type: TYPE_FP32
    dims: [1, 28, 28]
  }}
]
output [
  {{
    name: "{output_names[0]}"
    data_type: TYPE_FP32
    dims: [10]
  }}
]"""

    with open(config_path, "w") as f:
        f.write(config_content)

    mnist_model.metadata["inference_server"] = "triton"
    mnist_model.metadata["model_name"] = model_name
    
    # TODO figure out how best to save and display losses plot in kfp (maybe with tensorboard)

    


@dsl.pipeline(name='mnist-pipeline')
def mnist_pipeline():
    download_task = get_mnist_dataset()
    train_task = train_model(dataset=download_task.outputs["dataset"])

compiler.Compiler().compile(mnist_pipeline, package_path='v5_mnist_pipeline.yaml')

client = Client()

pipeline_version = client.upload_pipeline_version(
    pipeline_package_path='v5_mnist_pipeline.yaml',
    pipeline_version_name='v5.4',
    pipeline_id="b8519427-a9fa-4316-8f58-6ae349cdb6e2",
    description="force ir_version 9"
)
