import kfp
# import socket

KUBEFLOW_HOST = "kubeflow.local"
TARGET_IP = "ip_goes_here"
KFP_TOKEN = "token_goes_here"
NAMESPACE = "kubeflow-user-example-com"


# _orig_getaddrinfo = socket.getaddrinfo

# def _custom_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
#     if host == KUBEFLOW_HOST:
#         host = TARGET_IP
#     return _orig_getaddrinfo(host, port, family, type, proto, flags)

# socket.getaddrinfo = _custom_getaddrinfo

client = kfp.Client(host="http://10.96.50.121/pipeline",
                    existing_token=KFP_TOKEN,
                    namespace=NAMESPACE)

print(client.list_runs(namespace=NAMESPACE))
