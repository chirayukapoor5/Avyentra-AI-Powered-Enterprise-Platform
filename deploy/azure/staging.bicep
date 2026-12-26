targetScope = 'resourceGroup'

@description('An existing Container Apps environment with internal virtual-network ingress.')
param environmentId string

@description('Use a license-cleared image pinned by digest from an existing permitted registry.')
param image string

@description('Container app name dedicated to transient public-corpus staging.')
param appName string = 'avyentra-staging'

@description('Location of the existing Container Apps environment.')
param location string = resourceGroup().location

resource staging 'Microsoft.App/containerApps@2024-03-01' = {
  name: appName
  location: location
  tags: {
    workload: 'avyentra'
    lifecycle: 'transient-staging'
  }
  properties: {
    managedEnvironmentId: environmentId
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: false
        allowInsecure: false
        targetPort: 8000
        transport: 'auto'
      }
    }
    template: {
      containers: [
        {
          name: 'workspace'
          image: image
          env: [
            {
              name: 'AVYENTRA_DB'
              value: '/workspace/state/knowledge.db'
            }
            {
              name: 'AVYENTRA_PROVIDER'
              value: 'extractive'
            }
          ]
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/health'
                port: 8000
              }
              periodSeconds: 2
              failureThreshold: 30
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/ready'
                port: 8000
              }
              periodSeconds: 5
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/health'
                port: 8000
              }
              periodSeconds: 15
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
    }
  }
}

output revision string = staging.properties.latestRevisionName
