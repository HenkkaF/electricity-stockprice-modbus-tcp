import asyncio
import datetime
import logging
import requests
from pymodbus.server import StartTcpServer
from pymodbus.datastore import ModbusServerContext, ModbusSlaveContext
from pymodbus.datastore import ModbusSequentialDataBlock
from pymodbus.device import ModbusDeviceIdentification
from threading import Thread
import time

logging.basicConfig()
log = logging.getLogger()
log.setLevel(logging.INFO)

# Modbus holding registers count
REG_COUNT = 100

# Register 0 = current hour price (snt/kWh * 100 for integer)
# Registers 1-24 = today's 24 hourly prices * 100
# You can expand or adjust as needed

class PriceUpdater:
    def __init__(self, context):
        self.context = context
        self.prices = [0]*24
        self.current_day = None
        self.last_update = 0

    def fetch_prices(self):
        url = "https://api.porssisahko.net/v1/latest-prices.json"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            prices = data.get("prices", [])
            return prices
        except Exception as e:
            log.error(f"Failed to fetch prices: {e}")
            return None

    def update_prices(self):
        prices_data = self.fetch_prices()
        if not prices_data:
            return

        # Current time in Finnish local time (approximate DST handling)
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3)))
        today_date = now.date()

        # Initialize list to hold 24 hourly prices for today
        new_prices = [0] * 24

        for price_entry in prices_data:
            start_iso = price_entry.get("startDate")
            if not start_iso:
                continue

            # Parse timestamp and convert to Finland time
            dt = datetime.datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
            dt_local = dt.astimezone(datetime.timezone(datetime.timedelta(hours=3)))

            # Filter for today's prices
            if dt_local.date() == today_date:
                hour = dt_local.hour
                price = price_entry.get("price")
                if price is not None and 0 <= hour < 24:
                    new_prices[hour] = int(price * 100)

        # Debug: log each hour’s price
        for hour, price in enumerate(new_prices):
            log.info(f"Hour {hour:02d}: {price / 100:.2f} snt/kWh")

        # Register 0 = current hour price
        current_hour = now.hour
        self.context[0x00].setValues(3, 0, [new_prices[current_hour]])

        # Registers 1-24 = all today's prices
        self.context[0x00].setValues(3, 1, new_prices)

        # Update internal state
        self.prices = new_prices
        self.current_day = today_date
        self.last_update = time.time()

        log.info(f"Prices updated for {today_date}.")


    def run_loop(self):
        while True:
            now = datetime.datetime.now()
            # Update at start, then every 2 hours or if day changed
            need_update = False

            if self.current_day != now.date():
                need_update = True
            elif time.time() - self.last_update > 2 * 3600:
                need_update = True

            if need_update:
                self.update_prices()

            time.sleep(60)  # Check every minute

def run_server():
    # Create Modbus data store
    store = ModbusSlaveContext(
        hr=ModbusSequentialDataBlock(0, [0]*REG_COUNT)
    )
    context = ModbusServerContext(slaves=store, single=True)

    # Start price updater in separate thread
    updater = PriceUpdater(context)
    thread = Thread(target=updater.run_loop, daemon=True)
    thread.start()

    # Modbus server identification (optional)
    identity = ModbusDeviceIdentification()
    identity.VendorName = 'porssisahko'
    identity.ProductCode = 'PSK'
    identity.VendorUrl = 'https://porssisahko.net'
    identity.ProductName = 'Porssisahko Modbus TCP Server'
    identity.ModelName = 'PSK-1'
    identity.MajorMinorRevision = '1.0'

    # Start Modbus TCP server on port 5020 (non-privileged)
    StartTcpServer(context, identity=identity, address=("0.0.0.0", 5020))   #Change the IP AND PORT AS NEEDED


if __name__ == "__main__":
    run_server()
