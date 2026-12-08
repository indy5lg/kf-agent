def test_missing_script_does_not_create_job(authenticated_client):
    response = authenticated_client.post('/runs', json={'project': 'proj1'})
    assert response.status_code == 404
