import {test,expect} from '@playwright/test'
import {BuilderSession} from '../src/builderSession'

const input={spec:{left_marker:'S1',line_contains_is_regex:true,match_index:'2'},useSearch:true}
const scratch={spec:{left_marker:'draft'},useSearch:false}

test('builder: independent pauses, cancel, discard and session end',()=>{
  const s=new BuilderSession()
  s.apply('A',input,'original',true)
  s.pause('A',scratch)
  expect(s.read('B','').input).toBeUndefined()
  expect(s.read('A','original').input).toEqual(scratch)
  s.cancel('A')
  expect(s.read('A','original')).toEqual({input,stale:false})
  expect(s.read('A','manual').stale).toBe(true)
  s.apply('A',scratch,'new',false)
  s.discardField('A')
  expect(s.read('A','original').input).toEqual(input)
  expect(new BuilderSession().read('A','original').input).toBeUndefined()
})

test('builder: add, rename, copy, delete and undo/redo stay aligned with the draft',()=>{
  const s=new BuilderSession()
  s.apply('',input,'first',false)
  s.changed('Add','','A')
  expect(s.read('','').input).toBeUndefined()
  s.changed('Duplicate','A','B')
  s.read('B','first').input.spec.left_marker='mutated'
  expect(s.read('A','first').input).toEqual(input)
  s.apply('A',scratch,'new',false)
  s.changed('Replace','A','C')
  expect(s.read('A','first').input).toBeUndefined()
  expect(s.read('C','new').input).toEqual(scratch)
  expect(s.read('B','first').input).toEqual(input)
  s.changed('Meta','C')
  s.changed('Remove','C')
  expect(s.read('C','new').input).toBeUndefined()
  s.changed('Undo','B')
  expect(s.read('C','new').input).toEqual(scratch)
  s.changed('Undo','C')
  s.changed('Undo','C')
  expect(s.read('A','first').input).toEqual(input)
  s.changed('Redo','A')
  expect(s.read('C','new').input).toEqual(scratch)
})
