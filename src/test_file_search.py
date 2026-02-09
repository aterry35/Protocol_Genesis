from file_tools import FileTools
import os

def test():
    ft = FileTools()
    print("--- Testing Home Dir Search ---")
    # Should exist
    res = ft.find_file(".env") 
    print(f"Found .env: {res}")

    print("\n--- Testing System Wide Search ---")
    # TextEdit is usually in /System/Applications/TextEdit.app or /Applications
    # mdfind should find it by name "TextEdit.app"
    res = ft.find_file("TextEdit.app")
    print(f"Found TextEdit.app: {res}")

if __name__ == "__main__":
    test()
