---
id: kubernetes
summary: "Running a standalone instance on Kubernetes: example manifests for the Secret, the volume, the Deployment with its health probes, the Service and an Ingress, with PostgreSQL as an external dependency."
kind: how-to
since: 1.1.0
applies_to: pre-release
---

# Kubernetes { #kubernetes }

On Kubernetes, Taflor is one Deployment with a volume for `/data`. PostgreSQL is an external
dependency: a managed database of your provider, or one that an operator such as CloudNativePG
runs in the cluster. Taflor needs a database and a user that owns it, PostgreSQL 15 or later.
The manifests below are a starting point for the namespace `taflor`. Change the names, the
address and the storage class to your cluster's.

The [unattended setup](unattended.md) creates the first instance admin, so nobody has to read a
setup token from the pod's log.

## One replica { #replicas }

Without Redis, Taflor keeps the table's messages inside one process ([More
processes](scaling.md)), so the Deployment runs one replica with the strategy `Recreate`: an
upgrade stops the old pod before the new one starts. More replicas need `REDIS_URL` and a volume
that every pod can write to (`ReadWriteMany`), since the uploads and the plugins live in `/data`.

## The Secret { #secret }

```sh
kubectl create namespace taflor
kubectl -n taflor create secret generic taflor \
  --from-literal=secret-key="$(openssl rand -base64 48)" \
  --from-literal=database-password='<the database user'"'"'s password>' \
  --from-literal=admin-password='<the instance admin password>'
```

The Deployment mounts the Secret as files in `/run/secrets/taflor/`, and the `_FILE` variables
point there ([Secrets from files](unattended.md#secret-files)). The values never show up in the
pod's environment.

## The volume { #volume }

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: taflor-data
  namespace: taflor
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 10Gi
```

## The Deployment { #deployment }

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: taflor
  namespace: taflor
spec:
  replicas: 1
  strategy:
    type: Recreate
  selector:
    matchLabels:
      app: taflor
  template:
    metadata:
      labels:
        app: taflor
    spec:
      securityContext:
        runAsUser: 10001
        runAsGroup: 10001
        fsGroup: 10001
      containers:
        - name: taflor
          image: lorebase.eu/sven/taflor:1.11.0
          ports:
            - name: http
              containerPort: 8000
          env:
            - name: DATABASE_HOST
              value: postgres.example.internal
            - name: DATABASE_NAME
              value: taflor
            - name: DATABASE_USER
              value: taflor
            - name: DATABASE_PASSWORD_FILE
              value: /run/secrets/taflor/database-password
            - name: SECRET_KEY_FILE
              value: /run/secrets/taflor/secret-key
            - name: ALLOWED_HOSTS
              value: table.example.org
            - name: CSRF_TRUSTED_ORIGINS
              value: https://table.example.org
            - name: TABLE_BEHIND_PROXY
              value: "true"
            - name: TAFLOR_ADMIN_USERNAME
              value: ada
            - name: TAFLOR_ADMIN_PASSWORD_FILE
              value: /run/secrets/taflor/admin-password
            - name: TAFLOR_INSTANCE_NAME
              value: Nordlicht
            - name: TAFLOR_INSTANCE_PUBLIC_URL
              value: https://table.example.org
          volumeMounts:
            - name: data
              mountPath: /data
            - name: secrets
              mountPath: /run/secrets/taflor
              readOnly: true
          startupProbe:
            httpGet: &healthz
              path: /healthz
              port: http
              httpHeaders:
                - name: Host
                  value: table.example.org
                - name: X-Forwarded-Proto
                  value: https
            periodSeconds: 5
            failureThreshold: 60
          readinessProbe:
            httpGet: *healthz
            periodSeconds: 10
          livenessProbe:
            httpGet: *healthz
            periodSeconds: 30
            timeoutSeconds: 5
            failureThreshold: 3
      volumes:
        - name: data
          persistentVolumeClaim:
            claimName: taflor-data
        - name: secrets
          secret:
            secretName: taflor
```

The probes ask `/healthz` ([The health check](docker.md#health)). They send the public name as
`Host`, because Taflor answers 400 to a name that isn't in `ALLOWED_HOSTS`, and
`X-Forwarded-Proto: https`, so `SECURE_SSL_REDIRECT` doesn't redirect them. The start applies the
migrations before it serves, which can take a while after an upgrade: the startup probe gives it
five minutes. `kubectl apply` accepts the YAML anchors (`&healthz`, `*healthz`). Write the block
out three times for a tool that doesn't.

`fsGroup` gives the volume to the image's user 10001. The image's own `HEALTHCHECK` doesn't count
on Kubernetes. The probes replace it.

## Service and Ingress { #service }

```yaml
apiVersion: v1
kind: Service
metadata:
  name: taflor
  namespace: taflor
spec:
  selector:
    app: taflor
  ports:
    - name: http
      port: 80
      targetPort: http
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: taflor
  namespace: taflor
spec:
  rules:
    - host: table.example.org
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: taflor
                port:
                  name: http
  tls:
    - hosts: [table.example.org]
      secretName: taflor-tls
```

The Ingress controller has to pass WebSockets, keep idle connections open for an hour and take
uploads of 50 MB, as [Reverse proxy and TLS](reverse-proxy.md#nginx) describes for nginx. With a
higher `TABLE_MAX_UPLOAD_MB`, raise `proxy-body-size` too and keep it a little above that limit. With
ingress-nginx these annotations do that:

```yaml
metadata:
  annotations:
    nginx.ingress.kubernetes.io/proxy-body-size: 60m
    nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
    nginx.ingress.kubernetes.io/proxy-send-timeout: "3600"
```

`TABLE_TRUSTED_PROXIES` names where the Ingress controller's requests come from, so Taflor counts
failed logins per browser and not per controller. That is the controller pods' network, for
example the cluster's pod network `10.244.0.0/16`. Name it only when no other workload that you
don't trust runs in that network, because Taflor believes the client address that the named
addresses report.

## Operator commands { #commands }

```sh
kubectl -n taflor exec deploy/taflor -- taflor doctor
kubectl -n taflor exec deploy/taflor -- taflor backup
kubectl -n taflor cp <pod>:/data/backups ./taflor-backups
```

Back up the database with your provider's tools as well, or copy `taflor backup`'s archives off
the volume ([Backup and restore](backup.md)).
