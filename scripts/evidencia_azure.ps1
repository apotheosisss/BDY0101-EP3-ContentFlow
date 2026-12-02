# Registra la configuración real de la base en Azure (evidencia para el informe).
# Requiere Azure CLI con sesión iniciada (az login) y el .env del proyecto.
#
#   powershell -ExecutionPolicy Bypass -File scripts\evidencia_azure.ps1
#
# Comandos con que se creó el entorno (referencia; no se vuelven a ejecutar):
#   az group create -n rg-contentflow -l westus
#   az cosmosdb create -g rg-contentflow -n contentflow-mongo-wus --kind MongoDB `
#       --capabilities EnableServerless EnableMongo --locations regionName=westus
#   az resource update -g rg-contentflow -n contentflow-mongo-wus `
#       --resource-type Microsoft.DocumentDB/databaseAccounts --set properties.apiProperties.serverVersion=4.2
#   python scripts\cargar_datos.py     # crea la BD contentflow, las 5 colecciones y sus índices
param([string]$Grupo = 'rg-contentflow', [string]$Cuenta = 'contentflow-mongo-wus', [string]$Base = 'contentflow')

$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent $PSScriptRoot
$salida = Join-Path $raiz 'docs\evidencias\azure_configuracion.txt'
New-Item -ItemType Directory -Force (Split-Path $salida) | Out-Null

$texto = @()
$texto += "Evidencia de configuración Azure Cosmos DB — $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
$texto += ''
$texto += '> az account show'
$texto += (az account show --query '{suscripcion:name, estado:state}' -o table | Out-String).TrimEnd()
$texto += ''
$texto += "> az cosmosdb show -g $Grupo -n $Cuenta"
$texto += (az cosmosdb show -g $Grupo -n $Cuenta --query '{cuenta:name, tipo:kind, region:locations[0].locationName, version:apiProperties.serverVersion, consistencia:consistencyPolicy.defaultConsistencyLevel, tls:minimalTlsVersion, estado:provisioningState}' -o table | Out-String).TrimEnd()
$texto += ''
$texto += "> az cosmosdb show ... capacidades"
$texto += (az cosmosdb show -g $Grupo -n $Cuenta --query 'capabilities[].name' -o tsv | Out-String).TrimEnd()
$texto += ''
$texto += "> az cosmosdb mongodb database list -g $Grupo -a $Cuenta"
$texto += (az cosmosdb mongodb database list -g $Grupo -a $Cuenta --query '[].{base:name}' -o table | Out-String).TrimEnd()
$texto += ''
$texto += "> az cosmosdb mongodb collection list -g $Grupo -a $Cuenta -d $Base"
$texto += (az cosmosdb mongodb collection list -g $Grupo -a $Cuenta -d $Base --query '[].{coleccion:name, indices:length(resource.indexes)}' -o table | Out-String).TrimEnd()
$texto += ''
$texto += '> python scripts\cargar_datos.py --verificar   (conexión PyMongo y conteo de documentos)'
$py = Join-Path $raiz '.venv\Scripts\python.exe'
$texto += (& $py -W ignore (Join-Path $raiz 'scripts\cargar_datos.py') --verificar | Out-String).TrimEnd()

[IO.File]::WriteAllText($salida, ($texto -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $false))
Get-Content $salida -Encoding UTF8
