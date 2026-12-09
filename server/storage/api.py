"""Accounts, history and groups over HTTP (Member D).

Auth: POST /login returns a token. Send it as  Authorization: Bearer <token>
(or ?token=<token> where headers are awkward, e.g. EventSource)."""
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel

from .db import store

router = APIRouter()


class Credentials(BaseModel):
    username: str
    password: str


class NewGroup(BaseModel):
    name: str
    members: List[str] = []


class NewMember(BaseModel):
    username: str


def current_user(authorization: Optional[str] = Header(None),
                 token: Optional[str] = Query(None)) -> str:
    """Dependency: the username behind the request's token, or 401."""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    user = store.user_for_token(token)
    if user is None:
        raise HTTPException(401, "UNAUTHORIZED")
    return user


def bearer(authorization: Optional[str] = Header(None),
           token: Optional[str] = Query(None)) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return token


def group_for_member(gid: int, user: str):
    group = store.get_group(gid)
    if group is None or user not in group["members"]:
        raise HTTPException(404, "no such group")   # same answer for "not yours": no probing
    return group


# ------------------------------------------------------------------ accounts
@router.post("/register", status_code=201)
def register(c: Credentials):
    try:
        created = store.create_user(c.username, c.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not created:
        raise HTTPException(409, "username taken")
    return {"username": c.username}


@router.post("/login")
def login(c: Credentials):
    if not store.check_password(c.username, c.password):
        raise HTTPException(401, "wrong username or password")
    return {"token": store.create_token(c.username), "username": c.username}


@router.post("/logout", status_code=204)
def logout(token: Optional[str] = Depends(bearer), user: str = Depends(current_user)):
    store.delete_token(token)
    return Response(status_code=204)


@router.get("/me")
def me(user: str = Depends(current_user)):
    return {"username": user, "groups": store.get_user_groups(user)}


@router.get("/users")
def users(user: str = Depends(current_user)):
    """Everyone registered: the client's conversation list (with /groups)."""
    return store.list_users()


# ------------------------------------------------------------------ history
@router.get("/history")
def history(with_: Optional[str] = Query(None, alias="with"),
            since: int = Query(0, ge=0),
            limit: int = Query(200, ge=1, le=1000),
            user: str = Depends(current_user)):
    """Conversation history so any device sees the full chat after login.
    ?with=bob  or  ?with=group:12  or nothing (all of the user's messages)."""
    if with_ is not None and with_.startswith("group:"):
        gid = with_[6:]
        if not gid.isdigit():
            raise HTTPException(400, "bad group id")
        group_for_member(int(gid), user)
    return store.get_history(user, with_, since, limit)


# ------------------------------------------------------------------ groups
@router.get("/groups")
def my_groups(user: str = Depends(current_user)):
    return store.get_user_groups(user)


@router.post("/groups", status_code=201)
def create_group(g: NewGroup, user: str = Depends(current_user)):
    name = g.name.strip()
    if not 1 <= len(name) <= 64:
        raise HTTPException(400, "group name: 1-64 characters")
    unknown = [m for m in g.members if not store.user_exists(m)]
    if unknown:
        raise HTTPException(400, f"unknown users: {', '.join(unknown)}")
    return store.create_group(name, user, g.members)


@router.get("/groups/{gid}")
def get_group(gid: int, user: str = Depends(current_user)):
    return group_for_member(gid, user)


@router.post("/groups/{gid}/members")
def add_member(gid: int, m: NewMember, user: str = Depends(current_user)):
    """Any member can add someone."""
    group_for_member(gid, user)
    if not store.user_exists(m.username):
        raise HTTPException(400, "unknown user")
    store.add_member(gid, m.username)
    return store.get_group(gid)


@router.delete("/groups/{gid}/members/{username}")
def remove_member(gid: int, username: str, user: str = Depends(current_user)):
    """The owner can remove anyone; everyone else can only leave."""
    group = group_for_member(gid, user)
    if username != user and user != group["owner"]:
        raise HTTPException(403, "only the owner can remove others")
    store.remove_member(gid, username)
    return store.get_group(gid) if store.is_member(gid, user) else {"left": gid}
