def test_pipeline_preparation_is_unavailable_without_executing_script(authenticated_client):
    response = authenticated_client.post(
        "/runs", json={"project": "proj1", "preset_prompt": "Convert to a Kubeflow pipeline"}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Pipeline preparation is not yet available."
