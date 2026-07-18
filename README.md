# TAK SAT-Alerts Plugin

**Satellite pass prediction and alerts for TAK-Server.**

Monitors satellite passes over user-defined geofences (Areas of Operation) and sends real-time CoT alerts to TAK clients.

---

## Features

- ✅ **TLE Data Ingestion** - Automatic updates from CelesTrak
- ✅ **Orbital Prediction** - SGP4 propagation model via Skyfield
- ✅ **Geofence Monitoring** - Alert when satellites pass over defined AOs
- ✅ **Multiple Categories** - ISS, Starlink, GPS, military, amateur satellites
- ✅ **mTLS Security** - Certificate-based authentication with TAK-Server
- ✅ **Docker Deployment** - Standalone containerized service
- ✅ **Health Monitoring** - Built-in status reporting

---

## Quick Start

### 1. Clone Repository
```bash
git clone https://github.com/yourorg/tak-plugin-sat-alerts
cd tak-plugin-sat-alerts
```

### 2. Run Setup
```bash
./setup.sh
```

The setup script will:
- Create `.env` from template
- Prompt for TAK-Server connection details
- Prompt for geofence (AO) configuration
- Validate certificate presence
- Vendor takgateway library

### 3. Generate Certificates

On your **TAK-Server**:
```bash
cd /opt/tak/certs
./makeCert.sh client sat-alerts-plugin
```

Copy certificates to plugin host:
```bash
scp sat-alerts-plugin.pem user@plugin-host:/path/to/tak-plugin-sat-alerts/certs/client.pem
scp sat-alerts-plugin-key.pem user@plugin-host:/path/to/tak-plugin-sat-alerts/certs/client-key.pem
scp ca.pem user@plugin-host:/path/to/tak-plugin-sat-alerts/certs/ca.pem
```

### 4. Deploy
```bash
docker-compose build
docker-compose up -d
```

### 5. Verify
```bash
docker-compose logs -f
```

You should see:
```
SAT-Alerts Plugin starting...
Updating TLE data from CelesTrak...
Loaded 150 satellites
Connected to TAK-Server via mTLS
Health: healthy | Components: 3
```

---

## Configuration

All configuration is in `.env` (created from `.env.template`).

### TAK-Server Connection (mTLS)

```bash
TAK_HOST=10.0.0.50
TAK_PORT=8089
TAK_PROTOCOL=tcp
TAK_USE_TLS=true
TAK_CERT_PATH=/certs/client.pem
TAK_KEY_PATH=/certs/client-key.pem
TAK_CA_PATH=/certs/ca.pem
```

### Satellite Categories

Choose which satellite categories to track:

```bash
SAT_TLE_CATEGORIES=stations,visual,gps,starlink
```

**Available categories:**
- `stations` - ISS, Tiangong, space stations
- `visual` - Bright satellites visible to naked eye
- `active` - All active satellites
- `starlink` - SpaceX Starlink constellation
- `gps` - GPS navigation satellites
- `military` - Military/reconnaissance satellites

### Geofences (Areas of Operation)

Define circular geofences to monitor:

```bash
# Format: NAME:LAT:LON:RADIUS_KM
SAT_GEOFENCES=PRIMARY_AO:37.7749:-122.4194:100;BACKUP_AO:34.0522:-118.2437:150
```

**Examples:**
- San Francisco Bay Area: `SFO:37.7749:-122.4194:100`
- Washington DC: `DC:38.9072:-77.0369:50`
- Multiple AOs: Separate with semicolons

### Timing Configuration

```bash
# Update TLE data every 24 hours
SAT_TLE_UPDATE_INTERVAL=86400

# Check for passes every 5 minutes
SAT_CHECK_INTERVAL=300

# Predict passes 24 hours ahead
SAT_PREDICTION_WINDOW=24

# Only alert on passes above 10° elevation
SAT_MIN_ELEVATION=10.0

# Send alert 15 minutes before pass
SAT_ALERT_ADVANCE_MINUTES=15
```

---

## How It Works

### 1. TLE Data Ingestion

Every 24 hours (or on startup), the plugin fetches Two-Line Element (TLE) data from CelesTrak:

```
https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=tle
```

TLEs describe satellite orbital parameters and are updated daily by NORAD.

### 2. Orbital Prediction

Using the SGP4 propagation model (via [Skyfield](https://rhodesmill.org/skyfield/)), the plugin predicts when satellites will be visible from each geofence location.

### 3. Pass Detection

For each geofence, the plugin calculates:
- **Rise time** - When satellite appears above horizon
- **Culmination** - Highest point in sky (max elevation)
- **Set time** - When satellite disappears below horizon
- **Azimuth** - Compass direction at culmination
- **Distance** - Range to satellite in km

### 4. Alert Generation

When a pass is imminent (within `SAT_ALERT_ADVANCE_MINUTES`), a CoT alert is sent:

```xml
<event version="2.0" uid="sat-alert-ISS-..." type="b-m-p-w-ALERT" ...>
  <point lat="37.7749" lon="-122.4194" hae="420000" .../>
  <detail>
    <contact callsign="SAT: ISS (ZARYA)"/>
    <remarks>
      Satellite pass over PRIMARY_AO
      Rise: 03:15:30 UTC
      Culminate: 03:18:45 UTC
      Set: 03:22:10 UTC
      Max Elevation: 67.3°
      Azimuth: 245.1°
    </remarks>
    <satellite_name>ISS (ZARYA)</satellite_name>
    <max_elevation_deg>67.3</max_elevation_deg>
  </detail>
</event>
```

TAK clients display the alert on the map with satellite metadata.

---

## Use Cases

### 1. Executive Protection
- Monitor overhead reconnaissance satellites
- Identify GPS satellite availability for navigation
- Track ISS passes for OPSEC planning

### 2. SAR Operations
- Satellite phone connectivity planning (Iridium passes)
- GPS constellation health for rescue coordination

### 3. Red Team Training
- Simulate overhead surveillance awareness
- Test comms during GPS degradation scenarios

### 4. Astronomy / Education
- ISS spotting for morale events
- Starlink train visibility for citizen science

---

## Operational Notes

### Elevation Angle

`SAT_MIN_ELEVATION` filters out low passes that may be:
- Obscured by terrain/buildings
- Too brief to be useful
- Lower signal quality (for satellite phones/nav)

**Recommended values:**
- **10°** - Urban areas (default)
- **20°** - Mountainous terrain
- **5°** - Open ocean/desert

### Alert Timing

`SAT_ALERT_ADVANCE_MINUTES` controls when alerts are sent:
- **15 min** - Standard (gives time to prepare)
- **30 min** - Longer operations (position camera, prepare radio)
- **5 min** - Just-in-time awareness

### TLE Update Frequency

TLEs degrade over time due to atmospheric drag and orbital maneuvers:
- **24 hours** (default) - Sufficient for most satellites
- **12 hours** - LEO satellites with high drag (ISS)
- **7 days** - GEO satellites (GPS, geostationary comms)

CelesTrak updates TLEs daily, so updating more frequently than 24h provides minimal benefit.

---

## Troubleshooting

### No Alerts Appearing

1. **Check geofence configuration**
   ```bash
   docker-compose logs | grep "Loaded geofence"
   ```
   Verify latitude/longitude are correct.

2. **Check prediction window**
   ```bash
   docker-compose logs | grep "passes predicted"
   ```
   If 0 passes, try:
   - Increase `SAT_PREDICTION_WINDOW` (to 48 hours)
   - Decrease `SAT_MIN_ELEVATION` (to 5°)
   - Add more satellite categories

3. **Verify TLE data**
   ```bash
   ls -lh data/satellites.tle
   docker-compose logs | grep "satellites loaded"
   ```

### Connection Errors

```
Failed to connect to TAK-Server
```

**Check:**
- TAK-Server is reachable: `ping $TAK_HOST`
- Port is correct (usually 8089 for mTLS, 8443 for HTTPS)
- Certificates are valid:
  ```bash
  openssl x509 -in certs/client.pem -text -noout
  ```
- Certificate paths in `.env` match volume mounts in `docker-compose.yml`

### Certificate Errors

```
SSL: CERTIFICATE_VERIFY_FAILED
```

**Causes:**
- Client cert not trusted by TAK-Server CA
- CA cert is incorrect or expired
- Clock skew (check system time)

**Fix:**
Re-generate certificates from TAK-Server and ensure you're copying the correct `ca.pem`.

---

## Development

### Local Testing (No Docker)

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Copy takgateway library
cp -r ../tak-plugin-gateway/src/takgateway src/

# Set environment
export $(cat .env | xargs)

# Run
python src/sat_alerts.py
```

### Adding Custom Satellite Sources

Edit `src/sat_alerts.py` and add to `SatelliteTracker.TLE_SOURCES`:

```python
TLE_SOURCES = {
    ...
    "custom": "https://example.com/satellites.tle",
}
```

Then add `custom` to `SAT_TLE_CATEGORIES` in `.env`.

---

## Security Best Practices

1. **Never commit `.env` or certificates** to Git
   - Use `.env.template` for examples
   - Keep `.env`, `*.pem`, `*.key` in `.gitignore`

2. **Rotate certificates** per your org policy
   - TAK-Server admin revokes old cert
   - Generate new cert
   - Update `certs/` directory
   - Restart container

3. **Restrict TLE sources**
   - Only use trusted sources (CelesTrak, Space-Track)
   - Validate downloaded data before parsing

4. **Use Docker secrets** in production
   - Mount secrets as files (not env vars)
   - Restrict container filesystem access

---

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make changes and add tests
4. Run linters: `ruff check . && black .`
5. Submit pull request

---

## License

Apache License 2.0 - see [LICENSE](LICENSE) file.

---

## Related Projects

- [tak-plugin-gateway](https://github.com/yourorg/tak-plugin-gateway) - Shared TAK library
- [tak-plugin-amber-alert](https://github.com/yourorg/tak-plugin-amber-alert) - AMBER Alert integration
- [tak-plugin-crime-heatmap](https://github.com/yourorg/tak-plugin-crime-heatmap) - Crime data overlays

---

## Support

- **Issues**: https://github.com/yourorg/tak-plugin-sat-alerts/issues
- **Discussions**: https://github.com/yourorg/tak-plugin-sat-alerts/discussions

---

**Built for operational security professionals.**  
Executive protection · SAR · Red team training · Space situational awareness
