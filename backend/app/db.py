import os
from functools import lru_cache

from supabase import Client, create_client


@lru_cache
def client() -> Client:
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"])


class Database:
    def log_request(self, row: dict) -> None:
        client().table("requests").insert(row).execute()

    def ping(self) -> None:
        client().table("requests").select("id").limit(1).execute()
