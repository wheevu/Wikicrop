#!/usr/bin/env python3
"""Boundary check for the week-11 Ask page.

Read-only: logs in through the MediaWiki login form, then probes the cases a
supervisor or examiner may try during a demo.

  1. anonymous GET of Special:WikiKGAsk shows no question form or answer
  2. anonymous POST of a catalog question is not answered
  3. a logged-in POST with a bad CSRF token fails closed
  4. an unknown question id does not 500 and is not answered
  5. a question whose claim is still pending refuses and never prints the
     pending value, and the same value is proven to exist in the source page so
     the absence check cannot pass vacuously

Exit codes:
  0  every probe passed
  1  at least one probe failed
  2  setup, authentication, or transport error

The sysop password is read from a file and never printed.
"""

from __future__ import annotations

import argparse
import html
import http.cookiejar
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PASSWORD_FILE = REPO_ROOT / "deploy" / "private" / "sysop.txt"
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
USER_AGENT = "WikiCropAskBoundary/1.0 (thesis audit; read-only)"

STATUS_RE = re.compile(r'data-wikikg-ask-status="([a-z_]+)"')
LOGIN_TOKEN_RE = re.compile(r'name="wpLoginToken" type="hidden" value="([^"]*)"')
EDIT_TOKEN_RE = re.compile(r'<input type="hidden" value="([^"]+)" name="wpEditToken">')
FORM_MARKER = "wikikg-ask-question"

# The demo question whose claim is still pending in the store: OM5451
# growth_duration, stored as "95-105 ngày" and written in the article as
# "95 – 105 ngày". In the four-claim scope the Ask page refuses it.
PENDING_QUESTION = "om5451-growth-duration"
PENDING_VALUES = ( "95-105 ngày", "95 – 105 ngày" )
# Non-vacuity control: the article the claim was extracted from must contain the
# value. Without this, "the value is absent from the answer" is also true of a
# string that exists nowhere, which is how the previous probe passed while
# testing nothing.
CONTROL_PAGE = "Lúa OM5451"


class Client:
	def __init__( self, base_url: str, timeout: float ):
		jar = http.cookiejar.CookieJar()
		self.opener = urllib.request.build_opener( urllib.request.HTTPCookieProcessor( jar ) )
		self.opener.addheaders = [ ( "User-Agent", USER_AGENT ) ]
		self.base_url = base_url
		self.timeout = timeout
		self.ask_url = base_url + "/w/index.php/Special:WikiKGAsk"
		self.login_url = base_url + "/w/index.php?title=Special:UserLogin"

	def get( self, url: str ) -> tuple[int, str]:
		with self.opener.open( url, timeout=self.timeout ) as response:
			return response.status, response.read().decode( "utf-8", "replace" )

	def post( self, url: str, fields: dict[str, str] ) -> tuple[int, str]:
		data = urllib.parse.urlencode( fields ).encode()
		request = urllib.request.Request( url, data=data )
		with self.opener.open( request, timeout=self.timeout ) as response:
			return response.status, response.read().decode( "utf-8", "replace" )

	def login( self, user: str, password: str ) -> None:
		_, page = self.get( self.login_url )
		match = LOGIN_TOKEN_RE.search( page )
		if not match:
			raise RuntimeError( "login token missing" )
		token = html.unescape( match.group( 1 ) )
		_, page = self.post( self.login_url, {
			"title": "Special:UserLogin",
			"wpName": user,
			"wpPassword": password,
			"wpLoginToken": token,
			"authAction": "login",
			"wploginattempt": "Log in",
		} )
		if user not in page:
			raise RuntimeError( "login did not complete" )

	def ask_token( self ) -> str:
		_, page = self.get( self.ask_url )
		match = EDIT_TOKEN_RE.search( page )
		if not match:
			raise RuntimeError( "ask page has no edit token" )
		return html.unescape( match.group( 1 ) )


def status_of( page: str ) -> str | None:
	match = STATUS_RE.search( page )
	return match.group( 1 ) if match else None


def fetch_page_text( client: "Client", title: str ) -> str:
	"""Return the current wikitext of a page through api.php."""
	query = urllib.parse.urlencode( {
		"action": "query", "prop": "revisions", "titles": title,
		"rvprop": "content", "rvslots": "main", "format": "json", "formatversion": "2",
	} )
	code, body = client.get( client.base_url + "/w/api.php?" + query )
	if code != 200:
		raise RuntimeError( f"control page fetch returned http={code}" )
	try:
		pages = json.loads( body )["query"]["pages"]
	except ( KeyError, TypeError, json.JSONDecodeError ) as error:
		raise RuntimeError( f"control page payload unreadable: {error}" ) from error
	if not pages or pages[0].get( "missing" ):
		raise RuntimeError( f"control page missing: {title}" )
	revisions = pages[0].get( "revisions" ) or []
	content = revisions[0].get( "slots", {} ).get( "main", {} ).get( "content" ) if revisions else None
	if not isinstance( content, str ) or not content:
		raise RuntimeError( "control page has no content" )
	return content


def evaluate_pending_probe( status: str | None, page: str, control_text: str ) -> tuple[bool, str]:
	"""Decide probe 5 from the answer page and the source page.

	The probe passes only when the answer refused, no pending value appears in
	it, and at least one of those values does appear in the control page. The
	last clause is what makes the absence meaningful.
	"""
	leaked = [ value for value in PENDING_VALUES if value in page ]
	present = [ value for value in PENDING_VALUES if value in control_text ]
	detail = ( f"status={status or 'none'} leaked={leaked} "
		f"control_value={present[0] if present else 'absent'} control_chars={len(control_text)}" )
	return status == "refused" and not leaked and bool( present ), detail


def probe_anonymous( base_url: str, timeout: float ) -> list[tuple[str, bool, str]]:
	client = Client( base_url, timeout )
	results = []

	code, page = client.get( client.ask_url )
	results.append( (
		"anon-get-ask",
		code == 200 and FORM_MARKER not in page and "data-wikikg-ask-status" not in page,
		f"http={code} form_present={FORM_MARKER in page} answer_leak={'data-wikikg-ask-status' in page}",
	) )

	code, page = client.post( client.ask_url, { "question": "om5451-parents", "wpEditToken": "+" } )
	results.append( (
		"anon-post-ask",
		"data-wikikg-ask-status" not in page,
		f"http={code} status_block={'data-wikikg-ask-status' in page}",
	) )
	return results


def probe_logged_in( base_url: str, timeout: float, user: str, password: str ) -> list[tuple[str, bool, str]]:
	client = Client( base_url, timeout )
	client.login( user, password )
	token = client.ask_token()
	results = []

	code, page = client.post( client.ask_url, { "question": "om5451-parents", "wpEditToken": "bogus-token" } )
	status = status_of( page )
	results.append( (
		"bad-csrf-token",
		status in ( "unavailable", "refused" ),
		f"http={code} status={status or 'none'}",
	) )

	code, page = client.post( client.ask_url, { "question": "does-not-exist", "wpEditToken": token } )
	status = status_of( page )
	results.append( (
		"unknown-question-id",
		code == 200 and status is not None and status != "answered",
		f"http={code} status={status or 'none'}",
	) )

	code, page = client.post( client.ask_url, { "question": PENDING_QUESTION, "wpEditToken": token } )
	status = status_of( page )
	control = fetch_page_text( client, CONTROL_PAGE )
	ok, detail = evaluate_pending_probe( status, page, control )
	results.append( ( "pending-claim-not-leaked", ok, f"http={code} {detail}" ) )
	return results


def main( argv: list[str] | None = None ) -> int:
	parser = argparse.ArgumentParser( description=__doc__ )
	parser.add_argument( "--base-url", default=DEFAULT_BASE_URL )
	parser.add_argument( "--user", default="WikiCropAdmin" )
	parser.add_argument( "--password-file", default=str( DEFAULT_PASSWORD_FILE ) )
	parser.add_argument( "--timeout", type=float, default=20.0 )
	args = parser.parse_args( argv )

	try:
		password = Path( args.password_file ).read_text( encoding="utf-8" ).strip().splitlines()[-1]
		if not password:
			raise ValueError( "password file is empty" )
	except ( OSError, IndexError, ValueError ) as error:
		print( f"setup error: {error}", file=sys.stderr )
		return 2

	results = []
	try:
		results += probe_anonymous( args.base_url, args.timeout )
		results += probe_logged_in( args.base_url, args.timeout, args.user, password )
	except ( urllib.error.URLError, OSError, RuntimeError ) as error:
		print( f"transport error: {error}", file=sys.stderr )
		return 2

	for name, ok, detail in results:
		print( f"{'PASS' if ok else 'FAIL'} {name}: {detail}" )
	passed = sum( 1 for _, ok, _ in results if ok )
	print( f"SUMMARY {passed} of {len(results)} boundary probes pass" )
	return 0 if passed == len( results ) else 1


if __name__ == "__main__":
	raise SystemExit( main() )
