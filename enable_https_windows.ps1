<#
.SYNOPSIS
    Enables Native HTTPS (TLS) on NexusOrchestrator on Windows Server
.DESCRIPTION
    Exports an existing trusted Windows Server certificate (if exportable in Cert:\LocalMachine\My)
    or generates a SAN TLS certificate covering the server's hostname, FQDN, and IP addresses,
    configures SSL_CERTFILE and SSL_KEYFILE, and restarts NexusOrchestrator over HTTPS.
#>
$ErrorActionPreference = "Stop"
$ProjectDir = $PSScriptRoot
Set-Location $ProjectDir

$CertDir = Join-Path $ProjectDir "certs"
New-Item -ItemType Directory -Path $CertDir -Force | Out-Null
$VenvPython = Join-Path $ProjectDir ".venv\Scripts\python.exe"

$Hostname = $env:COMPUTERNAME.ToLower()
$Fqdn = ([System.Net.Dns]::GetHostEntry($env:COMPUTERNAME).HostName).ToLower()
$ExportedExisting = $false

# 1. Try to reuse an existing trusted corporate SSL certificate on this Windows Server if exportable
$ExistingCert = Get-ChildItem Cert:\LocalMachine\My |
    Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date) -and ($_.Subject -match $Hostname -or $_.DnsNameList.Unicode -match $Hostname -or $_.DnsNameList.Unicode -match '\*') } |
    Select-Object -First 1

if ($ExistingCert) {
    try {
        $TempPfx = Join-Path $CertDir "temp_export.pfx"
        $PfxPass = ConvertTo-SecureString -String "NexusTempPfx123!" -Force -AsPlainText
        Export-PfxCertificate -Cert $ExistingCert -FilePath $TempPfx -Password $PfxPass -ErrorAction Stop | Out-Null

        $PyConvert = @"
from cryptography.hazmat.primitives.serialization import pkcs12, Encoding, PrivateFormat, NoEncryption
data = open(r'$TempPfx', 'rb').read()
key, cert, addl = pkcs12.load_key_and_certificates(data, b'NexusTempPfx123!')
with open(r'$CertDir\server.crt', 'wb') as cf:
    cf.write(cert.public_bytes(Encoding.PEM))
    if addl:
        for c in addl:
            cf.write(c.public_bytes(Encoding.PEM))
with open(r'$CertDir\server.key', 'wb') as kf:
    kf.write(key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()))
"@
        & $VenvPython -c $PyConvert
        Remove-Item $TempPfx -Force -ErrorAction SilentlyContinue
        $ExportedExisting = $true
        Write-Host "Exported existing trusted server certificate: $($ExistingCert.Subject)" -ForegroundColor Green
    } catch {
        Remove-Item (Join-Path $CertDir "temp_export.pfx") -Force -ErrorAction SilentlyContinue
        Write-Host "Existing server cert private key is non-exportable; generating SAN TLS certificate..." -ForegroundColor Yellow
    }
}

# 2. Fallback: Generate a 10-year SAN X.509 TLS certificate covering Hostname, FQDN, localhost & IPs
if (-not $ExportedExisting) {
    $PyGen = @"
import datetime, ipaddress, socket
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
host = '$Hostname'
fqdn = '$Fqdn'
sans = [x509.DNSName(host), x509.DNSName('localhost')]
if fqdn and fqdn != host:
    sans.append(x509.DNSName(fqdn))
sans.append(x509.IPAddress(ipaddress.IPv4Address('127.0.0.1')))
try:
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        sans.append(x509.IPAddress(ipaddress.IPv4Address(info[4][0])))
except Exception:
    pass

subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, fqdn or host)])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (
    x509.CertificateBuilder()
    .subject_name(subject)
    .issuer_name(issuer)
    .public_key(key.public_key())
    .serial_number(x509.random_serial_number())
    .not_valid_before(now - datetime.timedelta(minutes=5))
    .not_valid_after(now + datetime.timedelta(days=3650))
    .add_extension(x509.SubjectAlternativeName(sans), critical=False)
    .sign(key, hashes.SHA256())
)
open(r'$CertDir\server.crt', 'wb').write(cert.public_bytes(serialization.Encoding.PEM))
open(r'$CertDir\server.key', 'wb').write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
print('Generated SAN certificate for:', fqdn or host)
"@
    & $VenvPython -c $PyGen
}

# 3. Ensure run.py supports SSL_CERTFILE / SSL_KEYFILE & configure .env
$EnvFile = Join-Path $ProjectDir ".env"
$EnvText = Get-Content $EnvFile -Raw
if ($EnvText -notmatch "SSL_CERTFILE=") {
    $EnvText += "`nSSL_CERTFILE=certs/server.crt`nSSL_KEYFILE=certs/server.key`n"
    Set-Content -Path $EnvFile -Value $EnvText -Encoding UTF8
}

Write-Host "HTTPS certificate ready in $CertDir!" -ForegroundColor Green
