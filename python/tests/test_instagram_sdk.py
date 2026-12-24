import asyncio


async def main() -> None:
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            await test()
            print(f"{name} ok")


if __name__ == "__main__":
    asyncio.run(main())
