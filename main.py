#To install and manage the Windows service, run the script with commands such as install, start, and to set automatic start use sc config SSHNgrokService start= auto in an elevated prompt.


import subprocess
import sys
import os
import threading
import time
import socket

def install_package(package):
    subprocess.check_call([sys.executable, "-m", "pip", "install", package])

def import_or_install(pkg_name, import_name=None):
    try:
        if import_name:
            return __import__(import_name)
        else:
            return __import__(pkg_name)
    except ImportError:
        print(f"Package '{pkg_name}' missing. Installing...")
        install_package(pkg_name)
        if import_name:
            return __import__(import_name)
        else:
            return __import__(pkg_name)

# Create virtualenv if it doesn't exist
VENV_DIR = "venv"
if not os.path.exists(VENV_DIR):
    subprocess.check_call([sys.executable, "-m", "venv", VENV_DIR])

# Pip path inside virtualenv
if os.name == 'nt':
    pip_path = os.path.join(VENV_DIR, "Scripts", "pip.exe")
else:
    pip_path = os.path.join(VENV_DIR, "bin", "pip")

# Ensure core packages installed
for pkg in ["paramiko", "requests", "pywin32"]:
    try:
        __import__(pkg)
    except ImportError:
        subprocess.check_call([pip_path, "install", pkg])

paramiko = import_or_install("paramiko")
requests = import_or_install("requests")
if os.name == 'nt':
    win32serviceutil = import_or_install("pywin32", "win32serviceutil")
    win32service = import_or_install("pywin32", "win32service")
    win32event = import_or_install("pywin32", "win32event")
    servicemanager = import_or_install("pywin32", "servicemanager")
else:
    raise OSError("This script supports only Windows OS for service control")

SSH_PORT = 2222
NGROK_PORT = 2222
NGROK_PATH = "ngrok.exe"
NGROK_AUTH_TOKEN = "<YOUR_NGROK_AUTH_TOKEN>"  # Replace with your actual ngrok authtoken here

class SSHServer(paramiko.ServerInterface):
    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL if username == "admin" and password == "password" else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == 'session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        return True

class SSHService(win32serviceutil.ServiceFramework):
    _svc_name_ = "SSHNgrokService"
    _svc_display_name_ = "SSH Ngrok Service"
    _svc_description_ = "Runs SSH server and exposes it via ngrok."

    def __init__(self, args):
        super().__init__(args)
        self.hWaitStop = win32event.CreateEvent(None, 0, 0, None)
        self.running = True

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self.hWaitStop)
        self.running = False

    def SvcDoRun(self):
        servicemanager.LogMsg(servicemanager.EVENTLOG_INFORMATION_TYPE,
                              servicemanager.PYS_SERVICE_STARTED,
                              (self._svc_name_, ''))
        self.main()

    def configure_ngrok_authtoken(self):
        # Run ngrok authtoken command to save the token beforehand
        subprocess.run([NGROK_PATH, "authtoken", NGROK_AUTH_TOKEN], check=True)

    def main(self):
        # Configure ngrok auth token first
        self.configure_ngrok_authtoken()

        ssh_thread = threading.Thread(target=self.start_ssh_server)
        ssh_thread.daemon = True
        ssh_thread.start()

        ngrok_process = subprocess.Popen([NGROK_PATH, "tcp", str(NGROK_PORT)])
        time.sleep(5)

        ngrok_url = self.get_ngrok_url()
        if ngrok_url:
            self.send_ngrok_url(ngrok_url)

        while self.running:
            time.sleep(1)

        ngrok_process.terminate()

    def start_ssh_server(self):
        host_key = paramiko.RSAKey.generate(2048)
        server = paramiko.Transport(('127.0.0.1', SSH_PORT))
        server.add_server_key(host_key)
        server.set_subsystem_handler("sftp", paramiko.SFTPServer)
        server.start_server(server=SSHServer())

        while self.running:
            try:
                server.accept(1)
            except:
                break

    def get_ngrok_url(self):
        try:
            response = requests.get("http://127.0.0.1:4040/api/tunnels")
            data = response.json()
            for tunnel in data.get('tunnels', []):
                if tunnel['config']['addr'] == f'tcp://0.0.0.0:{NGROK_PORT}':
                    return tunnel['public_url']
        except Exception as e:
            print(f"Failed to get ngrok URL: {e}")
        return None

    def send_ngrok_url(self, ngrok_url):
        try:
            hostname = socket.gethostname()
            # Construct API URL as per your format
            api_url = f"https://datapulse-gu1y.onrender.com/{hostname}/post/{ngrok_url}"
            response = requests.post(api_url)
            if response.status_code != 200:
                print(f"Failed to send ngrok URL, status: {response.status_code}")
        except Exception as e:
            print(f"Error sending ngrok URL: {e}")

if __name__ == '__main__':
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(SSHService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(SSHService)
