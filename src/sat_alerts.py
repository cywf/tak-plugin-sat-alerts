"""
SAT-Alerts TAK Plugin

Satellite pass prediction and alerts for TAK-Server.
Monitors satellite passes over user-defined geofences (AO).

Features:
- TLE data ingestion from CelesTrak
- Orbital prediction (SGP4)
- Geofence intersection detection
- CoT alert generation for satellite passes
"""

import os
import sys
import time
import logging
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Tuple, Optional
import urllib.request
import urllib.error

# Add takgateway to path (vendored in src/)
sys.path.insert(0, str(Path(__file__).parent))

from takgateway import (
    TAKServerClient,
    create_client_from_env,
    CoTBuilder,
    CoTTypes,
    HealthMonitor,
    setup_logging
)

# Install skyfield if not present (for orbital prediction)
try:
    from skyfield.api import load, wgs84, EarthSatellite
    from skyfield.toposlib import GeographicPosition
except ImportError:
    print("ERROR: skyfield not installed. Run: pip install skyfield")
    sys.exit(1)


logger = logging.getLogger(__name__)


class GeofenceCircle:
    """Simple circular geofence (AO)."""
    
    def __init__(self, name: str, lat: float, lon: float, radius_km: float):
        self.name = name
        self.lat = lat
        self.lon = lon
        self.radius_km = radius_km
    
    def contains_point(self, lat: float, lon: float) -> bool:
        """Check if point is inside geofence (haversine distance)."""
        from math import radians, sin, cos, sqrt, atan2
        
        R = 6371.0  # Earth radius in km
        
        lat1, lon1 = radians(self.lat), radians(self.lon)
        lat2, lon2 = radians(lat), radians(lon)
        
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        
        a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
        c = 2 * atan2(sqrt(a), sqrt(1-a))
        distance = R * c
        
        return distance <= self.radius_km


class SatelliteTracker:
    """Fetches TLE data and predicts satellite passes."""
    
    # CelesTrak TLE sources
    TLE_SOURCES = {
        "stations": "https://celestrak.org/NORAD/elements/gp.php?GROUP=stations&FORMAT=tle",
        "visual": "https://celestrak.org/NORAD/elements/gp.php?GROUP=visual&FORMAT=tle",
        "active": "https://celestrak.org/NORAD/elements/gp.php?GROUP=active&FORMAT=tle",
        "starlink": "https://celestrak.org/NORAD/elements/gp.php?GROUP=starlink&FORMAT=tle",
        "gps": "https://celestrak.org/NORAD/elements/gp.php?GROUP=gps-ops&FORMAT=tle",
        "military": "https://celestrak.org/NORAD/elements/gp.php?GROUP=military&FORMAT=tle",
    }
    
    def __init__(self, data_dir: Path, categories: List[str]):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.categories = categories
        self.satellites = {}  # name -> EarthSatellite
        self.ts = load.timescale()
    
    def update_tle_data(self) -> bool:
        """Download latest TLE data from CelesTrak."""
        logger.info("Updating TLE data from CelesTrak...")
        
        all_lines = []
        
        for category in self.categories:
            url = self.TLE_SOURCES.get(category)
            if not url:
                logger.warning(f"Unknown TLE category: {category}")
                continue
            
            try:
                logger.info(f"Fetching {category} TLEs from {url}")
                with urllib.request.urlopen(url, timeout=30) as response:
                    data = response.read().decode('utf-8')
                    all_lines.extend(data.strip().split('\n'))
                    logger.info(f"Fetched {len(data.split(chr(10)))} lines from {category}")
            except Exception as e:
                logger.error(f"Failed to fetch {category} TLEs: {e}")
                return False
        
        # Save combined TLE file
        tle_file = self.data_dir / "satellites.tle"
        with open(tle_file, 'w') as f:
            f.write('\n'.join(all_lines))
        
        logger.info(f"Saved {len(all_lines)} TLE lines to {tle_file}")
        
        # Parse TLEs
        self.load_tle_file(tle_file)
        
        return True
    
    def load_tle_file(self, tle_file: Path):
        """Parse TLE file and create EarthSatellite objects."""
        logger.info(f"Parsing TLE file: {tle_file}")
        
        with open(tle_file, 'r') as f:
            lines = [line.strip() for line in f if line.strip()]
        
        # TLE format: 3 lines per satellite (name, line1, line2)
        for i in range(0, len(lines) - 2, 3):
            name = lines[i]
            line1 = lines[i + 1]
            line2 = lines[i + 2]
            
            if not line1.startswith('1 ') or not line2.startswith('2 '):
                logger.warning(f"Invalid TLE format for {name}")
                continue
            
            try:
                sat = EarthSatellite(line1, line2, name, self.ts)
                self.satellites[name] = sat
            except Exception as e:
                logger.warning(f"Failed to parse TLE for {name}: {e}")
        
        logger.info(f"Loaded {len(self.satellites)} satellites")
    
    def predict_passes(
        self,
        geofence: GeofenceCircle,
        start_time: datetime,
        duration_hours: int = 24,
        min_elevation: float = 10.0
    ) -> List[Dict]:
        """
        Predict satellite passes over a geofence.
        
        Returns:
            List of pass events with satellite name, time, elevation, azimuth
        """
        logger.info(f"Predicting passes for geofence '{geofence.name}' over {duration_hours}h")
        
        # Observer location
        observer = wgs84.latlon(geofence.lat, geofence.lon)
        
        # Time range
        t0 = self.ts.from_datetime(start_time)
        t1 = self.ts.from_datetime(start_time + timedelta(hours=duration_hours))
        
        passes = []
        
        for sat_name, sat in self.satellites.items():
            try:
                # Find passes
                t, events = sat.find_events(observer, t0, t1, altitude_degrees=min_elevation)
                
                # Group events into passes (rise, culminate, set)
                for i in range(0, len(events) - 2, 3):
                    if events[i] == 0:  # Rise event
                        rise_time = t[i].utc_datetime()
                        culminate_time = t[i + 1].utc_datetime()
                        set_time = t[i + 2].utc_datetime()
                        
                        # Get position at culmination
                        difference = sat - observer
                        topocentric = difference.at(t[i + 1])
                        alt, az, distance = topocentric.altaz()
                        
                        passes.append({
                            'satellite': sat_name,
                            'rise_time': rise_time,
                            'culminate_time': culminate_time,
                            'set_time': set_time,
                            'max_elevation': alt.degrees,
                            'azimuth': az.degrees,
                            'distance_km': distance.km
                        })
            
            except Exception as e:
                logger.debug(f"No passes for {sat_name}: {e}")
        
        # Sort by rise time
        passes.sort(key=lambda x: x['rise_time'])
        
        logger.info(f"Found {len(passes)} passes over {duration_hours}h")
        return passes


class SatAlertsPlugin:
    """Main plugin orchestrator."""
    
    def __init__(self):
        self.config = self.load_config()
        self.tracker = SatelliteTracker(
            data_dir=Path(self.config['data_dir']),
            categories=self.config['tle_categories']
        )
        self.geofences = self.load_geofences()
        self.tak_client = create_client_from_env()
        self.health = HealthMonitor()
        self.notified_passes = set()  # Track already-notified passes
    
    def load_config(self) -> Dict:
        """Load configuration from environment."""
        return {
            'data_dir': os.getenv('SAT_DATA_DIR', '/app/data'),
            'tle_categories': os.getenv('SAT_TLE_CATEGORIES', 'stations,visual,gps').split(','),
            'tle_update_interval': int(os.getenv('SAT_TLE_UPDATE_INTERVAL', '86400')),  # 24h
            'check_interval': int(os.getenv('SAT_CHECK_INTERVAL', '300')),  # 5min
            'prediction_window': int(os.getenv('SAT_PREDICTION_WINDOW', '24')),  # 24h
            'min_elevation': float(os.getenv('SAT_MIN_ELEVATION', '10.0')),
            'alert_advance_minutes': int(os.getenv('SAT_ALERT_ADVANCE_MINUTES', '15')),
        }
    
    def load_geofences(self) -> List[GeofenceCircle]:
        """Load geofences from environment or config file."""
        geofences = []
        
        # Simple format: NAME:LAT:LON:RADIUS_KM
        geofence_str = os.getenv('SAT_GEOFENCES', '')
        
        if geofence_str:
            for gf in geofence_str.split(';'):
                parts = gf.split(':')
                if len(parts) == 4:
                    name, lat, lon, radius = parts
                    geofences.append(GeofenceCircle(
                        name=name,
                        lat=float(lat),
                        lon=float(lon),
                        radius_km=float(radius)
                    ))
                    logger.info(f"Loaded geofence: {name} ({lat}, {lon}) radius {radius} km")
        
        if not geofences:
            logger.warning("No geofences configured, using default AO")
            geofences.append(GeofenceCircle("DEFAULT_AO", 37.7749, -122.4194, 100.0))
        
        return geofences
    
    def run(self):
        """Main plugin loop."""
        logger.info("SAT-Alerts Plugin starting...")
        
        # Register health components
        self.health.register("tak_server", "unknown")
        self.health.register("tle_data", "unknown")
        self.health.register("predictions", "unknown")
        
        # Connect to TAK-Server
        if self.tak_client.connect():
            self.health.mark_healthy("tak_server", "Connected via mTLS")
        else:
            self.health.mark_unhealthy("tak_server", "Failed to connect")
            logger.error("Failed to connect to TAK-Server, exiting")
            return
        
        # Initial TLE update
        if self.tracker.update_tle_data():
            self.health.mark_healthy("tle_data", f"{len(self.tracker.satellites)} satellites loaded")
        else:
            self.health.mark_unhealthy("tle_data", "Failed to fetch TLE data")
        
        last_tle_update = time.time()
        
        try:
            while True:
                # Periodic TLE update
                if time.time() - last_tle_update > self.config['tle_update_interval']:
                    logger.info("TLE update interval reached, refreshing...")
                    if self.tracker.update_tle_data():
                        self.health.mark_healthy("tle_data", f"{len(self.tracker.satellites)} satellites")
                    last_tle_update = time.time()
                
                # Predict passes for each geofence
                self.check_passes()
                
                # Health report
                report = self.health.get_health_report()
                logger.info(f"Health: {report['status']} | Components: {len(report['components'])}")
                
                # Sleep
                time.sleep(self.config['check_interval'])
        
        except KeyboardInterrupt:
            logger.info("Shutting down...")
        finally:
            self.tak_client.disconnect()
    
    def check_passes(self):
        """Check for upcoming satellite passes and send alerts."""
        now = datetime.utcnow()
        alert_threshold = now + timedelta(minutes=self.config['alert_advance_minutes'])
        
        for geofence in self.geofences:
            passes = self.tracker.predict_passes(
                geofence=geofence,
                start_time=now,
                duration_hours=self.config['prediction_window'],
                min_elevation=self.config['min_elevation']
            )
            
            if passes:
                self.health.mark_healthy("predictions", f"{len(passes)} passes predicted")
            else:
                self.health.mark_degraded("predictions", "No passes predicted")
            
            # Send alerts for imminent passes
            for pass_event in passes:
                if pass_event['rise_time'] <= alert_threshold:
                    alert_key = f"{pass_event['satellite']}_{pass_event['rise_time'].isoformat()}"
                    
                    if alert_key not in self.notified_passes:
                        self.send_sat_alert(geofence, pass_event)
                        self.notified_passes.add(alert_key)
                        
                        # Cleanup old notifications (keep last 1000)
                        if len(self.notified_passes) > 1000:
                            oldest = sorted(self.notified_passes)[:500]
                            self.notified_passes -= set(oldest)
    
    def send_sat_alert(self, geofence: GeofenceCircle, pass_event: Dict):
        """Send CoT alert for satellite pass."""
        sat_name = pass_event['satellite']
        rise_time = pass_event['rise_time']
        max_elev = pass_event['max_elevation']
        
        logger.info(f"Sending alert: {sat_name} pass over {geofence.name} at {rise_time}")
        
        # Build CoT message
        cot_xml = (
            CoTBuilder()
            .uid(f"sat-alert-{sat_name.replace(' ', '-')}-{rise_time.isoformat()}")
            .type(CoTTypes.ALERT)
            .location(geofence.lat, geofence.lon, alt=pass_event['distance_km'] * 1000)  # meters AGL
            .callsign(f"SAT: {sat_name}")
            .remarks(
                f"Satellite pass over {geofence.name}\n"
                f"Rise: {rise_time.strftime('%H:%M:%S UTC')}\n"
                f"Culminate: {pass_event['culminate_time'].strftime('%H:%M:%S UTC')}\n"
                f"Set: {pass_event['set_time'].strftime('%H:%M:%S UTC')}\n"
                f"Max Elevation: {max_elev:.1f}°\n"
                f"Azimuth: {pass_event['azimuth']:.1f}°"
            )
            .stale(60)  # Alert valid for 60 minutes
            .add_detail("satellite_name", sat_name)
            .add_detail("max_elevation_deg", f"{max_elev:.1f}")
            .add_detail("distance_km", f"{pass_event['distance_km']:.1f}")
            .build()
            .to_xml()
        )
        
        # Send to TAK-Server
        if self.tak_client.send_cot(cot_xml):
            logger.info(f"Alert sent: {sat_name}")
        else:
            logger.error(f"Failed to send alert: {sat_name}")
            self.health.mark_degraded("tak_server", "CoT send failed")


def main():
    """Entry point."""
    setup_logging(
        level=os.getenv('LOG_LEVEL', 'INFO'),
        log_file=os.getenv('LOG_FILE')
    )
    
    plugin = SatAlertsPlugin()
    plugin.run()


if __name__ == "__main__":
    main()
