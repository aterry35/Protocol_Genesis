import os
import subprocess
import glob

class FileTools:
    def __init__(self, root_dir=None):
        self.root_dir = root_dir or os.path.expanduser("~")

    def find_file(self, filename: str):
        """
        Recursively searches for a file in the root directory.
        Uses mdfind (Spotlight) on macOS for full system search.
        Returns a list of absolute paths.
        """
        matches = []
        try:
            # Use mdfind for instant system-wide search on macOS
            result = subprocess.run(["mdfind", f"kMDItemFSName == '{filename}'"], capture_output=True, text=True)
            if result.returncode == 0:
                paths = result.stdout.strip().split('\n')
                matches = [p for p in paths if p]
        except Exception as e:
            print(f"Search error: {e}")
            
        # Fallback to walk if mdfind failed or returned nothing (e.g. not indexed)
        if not matches:
             # Only fallback to user home to avoid massive scan
             for root, dirs, files in os.walk(self.root_dir):
                if filename in files:
                    matches.append(os.path.join(root, filename))
                    if len(matches) >= 3:
                        break
        return matches[:3]
