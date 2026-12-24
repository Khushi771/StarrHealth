import os
import unittest
from uuid import uuid4

import asyncpg

from app.core.config import database_settings
from app.db import claims


@unittest.skipUnless(os.getenv("TEST_POSTGRES") == "1", "Requires disposable PostgreSQL schema")
class DatabaseTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        schema = "test_" + uuid4().hex
        admin = await asyncpg.connect(**database_settings())
        self.addAsyncCleanup(admin.close)
        await admin.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(admin.execute, f"DROP SCHEMA {schema} CASCADE")
        pool = await asyncpg.create_pool(
            **database_settings(), min_size=1, max_size=2, server_settings={"search_path": schema}
        )
        self.addAsyncCleanup(pool.close)
        await claims.initialize(pool)

        self.pool = pool
