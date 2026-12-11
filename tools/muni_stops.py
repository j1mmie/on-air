#!/usr/bin/env python3
"""Look up 511 stop codes by name, from a laptop.

    python tools/muni_stops.py <511-token> --match "carl st"
    python tools/muni_stops.py <511-token> --line N --match cole
    python tools/muni_stops.py <511-token> --stop 13911        # live departures

Stop codes are direction-specific, so the two sides of one intersection get
separate codes. The quickest way to tell them apart is --stop on each: the one
whose DestinationName is downtown-ish is the inbound platform.

Mind the budget: 511 allows 60 requests an hour per token, shared across every
endpoint, and the device is spending some of them too.
"""

import argparse
import gzip
import json
import sys
import urllib.error
import urllib.request

BASE = "https://api.511.org/transit"


def fetch(path, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items() if v)
    request = urllib.request.Request(
        f"{BASE}/{path}?{query}",
        headers={"Accept": "application/json", "User-Agent": "on-air/muni_stops"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
    except urllib.error.HTTPError as error:
        sys.exit(f"511 returned {error.code}: {error.read()[:300].decode('utf-8', 'replace')}")
    # 511 prefixes its JSON with a UTF-8 BOM.
    return json.loads(body.decode("utf-8-sig"))


def list_stops(args):
    data = fetch("stops", api_key=args.token, operator_id=args.operator, line_id=args.line)
    frame = data["Contents"]["dataObjects"]["ScheduledStopPoint"]
    needle = (args.match or "").lower()
    hits = [s for s in frame if needle in str(s.get("Name", "")).lower()]
    if not hits:
        sys.exit(f"no stop name contains {args.match!r}")
    for stop in hits:
        location = stop.get("Location") or {}
        print(f"{stop.get('id'):>8}  {stop.get('Name', '').strip():<34}"
              f"  {location.get('Latitude', '')},{location.get('Longitude', '')}")


def show_stop(args):
    data = fetch("StopMonitoring", api_key=args.token, agency=args.operator,
                 stopCode=args.stop, format="json")
    delivery = data.get("ServiceDelivery") or data["Siri"]["ServiceDelivery"]
    print(f"as of {delivery.get('ResponseTimestamp')}")
    groups = delivery.get("StopMonitoringDelivery")
    if not isinstance(groups, list):
        groups = [groups]
    for group in groups:
        visits = group.get("MonitoredStopVisit") or []
        if not isinstance(visits, list):
            visits = [visits]
        for visit in visits:
            journey = visit.get("MonitoredVehicleJourney") or {}
            call = journey.get("MonitoredCall") or {}
            print(f"  {journey.get('LineRef'):<6} {journey.get('DirectionRef') or '?':<4}"
                  f" {str(journey.get('DestinationName'))[:24]:<26}"
                  f" {call.get('ExpectedArrivalTime') or call.get('AimedArrivalTime')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("token", help="511 API token (511.org/open-data/token)")
    parser.add_argument("--operator", default="SF", help="operator code, default SF (Muni)")
    parser.add_argument("--line", help="only stops on this line, e.g. N")
    parser.add_argument("--match", help="substring of the stop name")
    parser.add_argument("--stop", help="stop code: show its live departures instead")
    args = parser.parse_args()

    if args.stop:
        show_stop(args)
    elif args.match:
        list_stops(args)
    else:
        parser.error("give --match or --stop")


if __name__ == "__main__":
    main()
