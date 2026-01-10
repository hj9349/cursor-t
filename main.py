#!/usr/bin/env python3
"""간단한 인사 프로그램"""


def greet(name: str) -> str:
    """이름을 받아 인사말을 반환합니다."""
    return f"안녕하세요, {name}님! 반갑습니다. 🎉"


def add(a: int, b: int) -> int:
    """두 숫자를 더합니다."""
    return a + b


def main():
    """메인 함수"""
    print(greet("세계"))
    print(f"1 + 2 = {add(1, 2)}")


if __name__ == "__main__":
    main()
