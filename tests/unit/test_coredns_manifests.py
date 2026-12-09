import pytest
from lightkube import ApiError
from ops.manifests import ManifestClientError

from coredns_manifests import CoreDNSManifests


def _invalid(kind: str, name: str) -> ApiError:
    return ApiError(
        status={"code": 422, "message": "invalid", "details": {"kind": kind, "name": name}}
    )


@pytest.fixture
def manifest(harness):
    harness.disable_hooks()
    harness.begin()
    yield CoreDNSManifests(harness.charm)


def test_steady_hash(manifest):
    hash1 = manifest.hash()
    hash2 = manifest.hash()
    assert hash1 == hash2


def test_service_cluster_ip(manifest):
    def service_ip():
        (service,) = (r.resource for r in manifest.resources if r.kind == "Service")
        return service.spec.clusterIP

    assert service_ip() is None
    manifest.cluster_ip = "10.152.183.67"
    assert service_ip() == "10.152.183.67"


def test_apply_falls_back_to_dynamic_cluster_ip(manifest, lk_client):
    def apply(obj, force):
        if obj.kind == "Service" and obj.spec.clusterIP:
            raise _invalid("Service", "kube-dns")

    lk_client.apply.side_effect = apply
    manifest.cluster_ip = "10.152.183.67"
    manifest.apply_manifests()

    applied = [c.args[0] for c in lk_client.apply.call_args_list]
    assert [s.spec.clusterIP for s in applied if s.kind == "Service"] == ["10.152.183.67", None]
    assert manifest.cluster_ip is None


@pytest.mark.parametrize(
    "cluster_ip,error",
    [
        (None, _invalid("Service", "kube-dns")),
        ("10.152.183.67", _invalid("Deployment", "coredns")),
    ],
)
def test_apply_raises_other_failures(manifest, lk_client, cluster_ip, error):
    lk_client.apply.side_effect = error
    manifest.cluster_ip = cluster_ip
    with pytest.raises(ManifestClientError):
        manifest.apply_manifests()
    lk_client.apply.assert_called_once()


def test_manipulations(harness, manifest):
    harness.update_config({"coredns_namespace": "kube-system"})
    assert len(manifest.resources) == 6, "Include Service Account"
    assert any(_.kind == "ServiceAccount" for _ in manifest.resources)


def test_manipulations_no_sa(harness, manifest):
    harness.update_config({"coredns_namespace": "{model}"})
    assert len(manifest.resources) == 5
    assert not any(_.kind == "ServiceAccount" for _ in manifest.resources)


def test_namespace_config(harness, manifest):
    harness.update_config({"coredns_namespace": "custom-namespace"})
    assert manifest.evaluate() is None
    for resource in manifest.resources:
        if resource.kind in ["ClusterRole", "ClusterRoleBinding"]:
            assert resource.namespace is None
        else:
            assert resource.namespace == "custom-namespace"

    harness.update_config({"coredns_namespace": "{model}"})
    assert manifest.evaluate() is None
    for resource in manifest.resources:
        if resource.kind in ["ClusterRole", "ClusterRoleBinding"]:
            assert resource.namespace is None
        else:
            assert resource.namespace == harness.model.name

    harness.update_config({"coredns_namespace": ""})
    with pytest.raises(KeyError):
        manifest.resources
    assert "coredns_namespace" in manifest.evaluate()
