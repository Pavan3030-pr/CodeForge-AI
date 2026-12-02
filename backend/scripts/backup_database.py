"""Host-local database snapshot or restore to a NEW path."""
import argparse
from codeforge.operations import backup_database

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("destination")
    args=parser.parse_args()
    print(backup_database(args.source,args.destination))
